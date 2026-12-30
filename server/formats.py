import csv
import io
import json
import re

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
    lines = [f"{label}: {field_value(address, field)}" for field, label in LABELS]
    years = field_value(address, "christmas_years") or []
    if not isinstance(years, (list, tuple, set)):
        years = [years]
    lines.append(f"Kerstkaartjaren: {', '.join(str(year) for year in sorted(years))}")
    return "\n".join(lines)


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
