import csv
import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

from .validation import canonical_key, field_value

LABELS = (
    ("first_name", "Voornaam"),
    ("last_name", "Achternaam"),
    ("street", "Straat"),
    ("house_number", "Huisnummer"),
    ("postal_code", "Postcode"),
    ("city", "Plaats"),
    ("category", "Categorie"),
)
CSV_HEADERS = [label for _, label in LABELS] + ["Kerstkaartjaren"]


def parse_labeled_text(text):
    entries = []
    current = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                entries.append(current)
                current = {}
            continue
        match = re.match(r"^([^:]{1,60}):[ \t]*(.*)$", line)
        field = canonical_key(match.group(1)) if match else None
        if field is None:
            raise ValueError(f"Regel niet herkend: {raw_line[:80]}")
        if field == "first_name" and "first_name" in current:
            entries.append(current)
            current = {}
        current[field] = match.group(2).strip()
    if current:
        entries.append(current)
    return entries


def looks_labeled(text):
    for raw_line in text.splitlines():
        match = re.match(r"^\s*([^:]{1,60}):", raw_line)
        if match and canonical_key(match.group(1)) is not None:
            return True
    return False


def parse_delimited_text(text):
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in text.splitlines()[0] else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames or not any(canonical_key(header) for header in reader.fieldnames if header):
        raise ValueError("Geen bekende adreskolommen gevonden in de geplakte tekst.")
    entries = []
    for row in reader:
        if any(str(value or "").strip() for value in row.values()):
            entries.append(dict(row))
    return entries


def parse_import_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Plak eerst één of meer adressen.")
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as error:
            raise ValueError(f"Ongeldige JSON: {error.msg}") from error
        if isinstance(data, dict) and isinstance(data.get("addresses"), list):
            data = data["addresses"]
        elif isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ValueError("JSON moet een adresobject of een lijst met adresobjecten bevatten.")
        return data
    if looks_labeled(text):
        entries = parse_labeled_text(text)
    else:
        entries = parse_delimited_text(text)
    if not entries:
        raise ValueError("Geen adressen gevonden in de geplakte tekst.")
    return entries


def address_to_text(address):
    name = " ".join(
        part for part in (
            field_value(address, "first_name"),
            field_value(address, "last_name"),
        ) if part
    ) or "Naamloos"
    street = " ".join(
        part for part in (
            field_value(address, "street"),
            field_value(address, "house_number"),
        ) if part
    )
    place = " ".join(
        part for part in (
            field_value(address, "postal_code"),
            field_value(address, "city"),
        ) if part
    )
    return "\n".join(line for line in (name, street, place) if line)


def addresses_to_text(addresses):
    return "\n\n".join(address_to_text(address) for address in addresses)


def addresses_to_csv(addresses):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_HEADERS, lineterminator="\n")
    writer.writeheader()
    for address in addresses:
        row = {label: field_value(address, field) for field, label in LABELS}
        years = field_value(address, "christmas_years") or []
        row["Kerstkaartjaren"] = ";".join(str(year) for year in sorted(years))
        writer.writerow(row)
    return output.getvalue()


def addresses_to_json(addresses):
    return json.dumps({"addresses": addresses}, ensure_ascii=False, indent=2) + "\n"


def _xlsx_col_name(index):
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _xlsx_cell(ref, value, style=None):
    style_attr = f' s="{style}"' if style is not None else ""
    if value is None or value == "":
        return f'<c r="{ref}"{style_attr}/>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"{style_attr}><v>{value}</v></c>'
    return f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def addresses_to_xlsx(addresses):
    headers = CSV_HEADERS
    rows = [headers]
    for address in addresses:
        row = [field_value(address, field) for field, _ in LABELS]
        years = field_value(address, "christmas_years") or []
        row.append(";".join(str(year) for year in sorted(years)))
        rows.append(row)

    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for col_index, value in enumerate(row):
            ref = f"{_xlsx_col_name(col_index)}{row_index}"
            style = 1 if row_index == 1 else None
            cells.append(_xlsx_cell(ref, value, style))
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    last_cell = f"{_xlsx_col_name(len(headers) - 1)}{len(rows)}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_cell}"/>'
        "<sheetViews><sheetView workbookViewId=\"0\"><pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/></sheetView></sheetViews>"
        '<sheetFormatPr defaultRowHeight="15"/>'
        "<cols>"
        '<col min="1" max="2" width="18" customWidth="1"/>'
        '<col min="3" max="3" width="24" customWidth="1"/>'
        '<col min="4" max="4" width="12" customWidth="1"/>'
        '<col min="5" max="5" width="12" customWidth="1"/>'
        '<col min="6" max="6" width="18" customWidth="1"/>'
        '<col min="7" max="7" width="20" customWidth="1"/>'
        '<col min="8" max="8" width="18" customWidth="1"/>'
        "</cols>"
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        '<sheet name="Adressen" sheetId="1" r:id="rId1"/>'
        "</sheets>"
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        "<font><sz val=\"11\"/><name val=\"Calibri\"/></font>"
        "<font><b/><sz val=\"11\"/><name val=\"Calibri\"/></font>"
        "</fonts>"
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        "</cellXfs>"
        '<cellStyles count="1"><cellStyle name="Normaal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        archive.writestr("xl/styles.xml", styles)
    return output.getvalue()
