import re
import unicodedata

TEXT_FIELDS = ("first_name", "last_name", "street", "house_number", "postal_code", "city")
CATEGORIES = ("familie", "vrienden", "overig")
CATEGORY_ALIASES = {
    "vrienden/collega's": "vrienden",
    "vrienden/collegas": "vrienden",
    "collega's": "vrienden",
    "collegas": "vrienden",
}
FIELD_ALIASES = {
    "id": "id",
    "address_id": "id",
    "adres_id": "id",
    "category": "category",
    "categorie": "category",
    "first_name": "first_name",
    "firstname": "first_name",
    "voornaam": "first_name",
    "given_name": "first_name",
    "givenname": "first_name",
    "last_name": "last_name",
    "lastname": "last_name",
    "achternaam": "last_name",
    "surname": "last_name",
    "family_name": "last_name",
    "street": "street",
    "straat": "street",
    "street_name": "street",
    "house_number": "house_number",
    "housenumber": "house_number",
    "huisnummer": "house_number",
    "huis_nr": "house_number",
    "number": "house_number",
    "postal_code": "postal_code",
    "postcode": "postal_code",
    "postalcode": "postal_code",
    "zip": "postal_code",
    "zipcode": "postal_code",
    "city": "city",
    "plaats": "city",
    "woonplaats": "city",
    "town": "city",
    "christmas_years": "christmas_years",
    "christmasyears": "christmas_years",
    "christmas_cards": "christmas_years",
    "christmascards": "christmas_years",
    "kerstkaart_jaren": "christmas_years",
    "kerstkaartjaren": "christmas_years",
    "kerstkaarten": "christmas_years",
    "years": "christmas_years",
    "jaren": "christmas_years",
    "address_line": "address_line",
    "addressline": "address_line",
    "street_address": "address_line",
    "streetaddress": "address_line",
    "straat_huisnummer": "address_line",
    "straat_en_huisnummer": "address_line",
    "adres": "address_line",
}
MAX_LENGTHS = {
    "first_name": 100,
    "last_name": 100,
    "street": 150,
    "house_number": 30,
    "postal_code": 20,
    "city": 100,
    "category": 30,
    "address_line": 200,
}
CAMEL_FIELDS = {
    "first_name": "firstName",
    "last_name": "lastName",
    "street": "street",
    "house_number": "houseNumber",
    "postal_code": "postalCode",
    "city": "city",
    "category": "category",
    "christmas_years": "christmasYears",
}


def normalize_key(value):
    ascii_value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_value.lower()).strip("_")


def canonical_key(value):
    return FIELD_ALIASES.get(normalize_key(value))


def clean_text(value, field):
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        raise ValueError(f"{field} moet een tekstwaarde zijn.")
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    maximum = MAX_LENGTHS.get(field, 200)
    if len(cleaned) > maximum:
        raise ValueError(f"{field} mag maximaal {maximum} tekens bevatten.")
    return cleaned


def parse_years(value):
    if value is None or value == "":
        return []
    values = value if isinstance(value, (list, tuple, set)) else re.split(r"[,;\s]+", str(value).strip())
    years = set()
    for item in values:
        if isinstance(item, bool) or not re.fullmatch(r"\d{4}", str(item).strip()):
            raise ValueError(f"Ongeldig kerstkaartjaar: {item}")
        year = int(str(item).strip())
        if not 1900 <= year <= 2200:
            raise ValueError(f"Kerstkaartjaar moet tussen 1900 en 2200 liggen: {year}")
        years.add(year)
    return sorted(years)


def split_address_line(value):
    cleaned = clean_text(value, "address_line")
    match = re.fullmatch(r"(.*\S)\s+(\d{1,5}(?:\s?[A-Za-z0-9-]+)?)", cleaned)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return cleaned, ""


def normalize_address(data):
    if not isinstance(data, dict):
        raise ValueError("Elk adres moet een object zijn.")
    values = {field: "" for field in TEXT_FIELDS}
    values["christmas_years"] = []
    values["category"] = "overig"
    values["id"] = None
    address_line = ""
    for key, value in data.items():
        field = canonical_key(key)
        if field is None:
            continue
        if field == "id":
            if value not in (None, ""):
                try:
                    values["id"] = int(value)
                except (TypeError, ValueError) as error:
                    raise ValueError("Adres-ID moet een getal zijn.") from error
                if values["id"] < 1:
                    raise ValueError("Adres-ID moet positief zijn.")
        elif field == "christmas_years":
            values["christmas_years"] = parse_years(value)
        elif field == "address_line":
            address_line = clean_text(value, field)
        else:
            values[field] = clean_text(value, field)
    category = values["category"].casefold() or "overig"
    values["category"] = CATEGORY_ALIASES.get(category, category)
    if values["category"] not in CATEGORIES:
        raise ValueError("Categorie moet familie, vrienden of overig zijn.")
    if address_line:
        street, house_number = split_address_line(address_line)
        if not values["street"]:
            values["street"] = street
        if not values["house_number"]:
            values["house_number"] = house_number
    if not values["first_name"] and not values["last_name"]:
        raise ValueError("Voornaam of achternaam is verplicht.")
    return values


def display_name(address):
    first_name = address.get("first_name", address.get("firstName", ""))
    last_name = address.get("last_name", address.get("lastName", ""))
    return " ".join(part for part in (first_name, last_name) if part) or "Naamloos"


def field_value(address, field):
    return address.get(field, address.get(CAMEL_FIELDS.get(field, field), ""))
