import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .validation import display_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS addresses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    street TEXT NOT NULL DEFAULT '',
    house_number TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'overig',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS christmas_cards (
    address_id INTEGER NOT NULL REFERENCES addresses(id) ON DELETE CASCADE,
    year INTEGER NOT NULL CHECK(year BETWEEN 1900 AND 2200),
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    PRIMARY KEY(address_id, year)
);
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    address_id INTEGER REFERENCES addresses(id) ON DELETE SET NULL,
    summary TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_addresses_name ON addresses(last_name, first_name);
CREATE INDEX IF NOT EXISTS idx_activities_created ON activities(created_at DESC);
"""


class NotFoundError(Exception):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def format_activity_list(items):
    items = list(dict.fromkeys(items))
    if len(items) < 2:
        return items[0] if items else "onbekend adres"
    if len(items) == 2:
        return f"{items[0]} en {items[1]}"
    return f"{', '.join(items[:-1])} en {items[-1]}"


def activity_address_name(row):
    suffix = {
        "created": " toegevoegd",
        "updated": " bijgewerkt",
        "deleted": " verwijderd",
    }[row["action"]]
    summary = row["summary"]
    return summary[:-len(suffix)] if summary.endswith(suffix) else summary


def activity_card_details(row):
    if row["action"] == "christmas_card_added":
        pattern = r"Kerstkaart (\d{4}) voor (.+) als verstuurd gemarkeerd"
    else:
        pattern = r"Markering kerstkaart (\d{4}) voor (.+) verwijderd"
    match = re.fullmatch(pattern, row["summary"])
    return (match.group(2), match.group(1)) if match else (row["summary"], None)


def activity_group_summary(rows):
    action = rows[0]["action"]
    if action in {"created", "updated", "deleted"}:
        names = [activity_address_name(row) for row in rows]
        noun = "het adres" if len(set(names)) == 1 else "de adressen"
        names = format_activity_list(names)
        if action == "created":
            return f"voegde {noun} van {names} toe"
        if action == "updated":
            return f"paste {noun} aan van {names}"
        return f"verwijderde {noun} van {names}"
    if action in {"christmas_card_added", "christmas_card_removed"}:
        cards = {}
        for row in rows:
            name, year = activity_card_details(row)
            if year is None:
                return rows[0]["summary"]
            cards.setdefault(name, set()).add(year)
        targets = [
            f"{name} ({', '.join(sorted(years, reverse=True))})"
            for name, years in cards.items()
        ]
        if sum(len(years) for years in cards.values()) == 1:
            name = next(iter(cards))
            year = next(iter(cards[name]))
            if action == "christmas_card_added":
                return f"markeerde kerstkaart {year} voor {name} als verstuurd"
            return f"verwijderde de markering voor kerstkaart {year} van {name}"
        if action == "christmas_card_added":
            return f"markeerde kerstkaarten als verstuurd voor {format_activity_list(targets)}"
        return f"verwijderde kerstkaartmarkeringen voor {format_activity_list(targets)}"
    if action == "imported":
        totals = [0, 0, 0]
        for row in rows:
            match = re.fullmatch(
                r"(\d+) adressen geïmporteerd \((\d+) nieuw, (\d+) bijgewerkt\)",
                row["summary"],
            )
            if match is None:
                return rows[0]["summary"]
            for index, value in enumerate(match.groups()):
                totals[index] += int(value)
        return f"importeerde {totals[0]} adressen ({totals[1]} nieuw, {totals[2]} bijgewerkt)"
    return rows[0]["summary"]


def activity_timestamp(row):
    return datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))


def group_activities(rows):
    groups = []
    latest_groups = {}
    ordered_rows = sorted(
        rows,
        key=lambda row: (activity_timestamp(row), row["id"]),
        reverse=True,
    )
    for row in ordered_rows:
        key = (row["actor"], row["action"])
        group = latest_groups.get(key)
        if (
            group is None
            or activity_timestamp(group[0]) - activity_timestamp(row) > timedelta(days=1)
        ):
            group = []
            groups.append(group)
            latest_groups[key] = group
        group.append(row)
    return groups


def activity_group_dict(rows):
    latest = rows[0]
    return {
        "id": latest["id"],
        "action": latest["action"],
        "addressId": latest["address_id"],
        "summary": activity_group_summary(rows),
        "actor": latest["actor"],
        "createdAt": latest["created_at"],
        "count": len(rows),
    }


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(addresses)").fetchall()
            }
            if "category" not in columns:
                connection.execute(
                    "ALTER TABLE addresses ADD COLUMN category TEXT NOT NULL DEFAULT 'overig'"
                )

    def years_for(self, connection, address_id):
        rows = connection.execute(
            "SELECT year FROM christmas_cards WHERE address_id = ? ORDER BY year",
            (address_id,),
        ).fetchall()
        return [row["year"] for row in rows]

    def to_dict(self, row, years):
        return {
            "id": row["id"],
            "firstName": row["first_name"],
            "lastName": row["last_name"],
            "street": row["street"],
            "houseNumber": row["house_number"],
            "postalCode": row["postal_code"],
            "city": row["city"],
            "category": row["category"],
            "christmasYears": years,
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def get_in_connection(self, connection, address_id):
        row = connection.execute("SELECT * FROM addresses WHERE id = ?", (address_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Adres {address_id} bestaat niet.")
        return self.to_dict(row, self.years_for(connection, address_id))

    def get_address(self, address_id):
        with self.connection() as connection:
            return self.get_in_connection(connection, address_id)

    def list_addresses(self, search="", year=None, card_status="all"):
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM addresses ORDER BY last_name COLLATE NOCASE, first_name COLLATE NOCASE, city COLLATE NOCASE, id"
            ).fetchall()
            year_rows = connection.execute(
                "SELECT address_id, year FROM christmas_cards ORDER BY year"
            ).fetchall()
            years_by_address = {}
            for row in year_rows:
                years_by_address.setdefault(row["address_id"], []).append(row["year"])
            addresses = [self.to_dict(row, years_by_address.get(row["id"], [])) for row in rows]
        needle = search.strip().casefold()
        if needle:
            addresses = [
                address for address in addresses
                if needle in " ".join(str(address.get(key, "")) for key in (
                    "firstName", "lastName", "street", "houseNumber", "postalCode", "city", "category"
                )).casefold()
            ]
        if year is not None and card_status != "all":
            addresses = [
                address for address in addresses
                if (year in address["christmasYears"]) == (card_status == "with")
            ]
        return addresses

    def record_activity(self, connection, action, address_id, summary, actor, created_at=None):
        connection.execute(
            "INSERT INTO activities(action, address_id, summary, actor, created_at) VALUES (?, ?, ?, ?, ?)",
            (action, address_id, summary, actor[:150], created_at or utc_now()),
        )

    def insert_address(self, connection, data, actor, created_at):
        cursor = connection.execute(
            """
            INSERT INTO addresses(
                first_name, last_name, street, house_number, postal_code, city, category, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["first_name"], data["last_name"], data["street"], data["house_number"],
                data["postal_code"], data["city"], data["category"], created_at, created_at,
            ),
        )
        address_id = cursor.lastrowid
        for year in data["christmas_years"]:
            connection.execute(
                "INSERT INTO christmas_cards(address_id, year, created_at, created_by) VALUES (?, ?, ?, ?)",
                (address_id, year, created_at, actor[:150]),
            )
        return address_id

    def update_in_connection(self, connection, address_id, data, actor, updated_at, merge_years=False):
        existing_years = self.years_for(connection, address_id)
        years = sorted(set(existing_years) | set(data["christmas_years"])) if merge_years else data["christmas_years"]
        connection.execute(
            """
            UPDATE addresses
            SET first_name = ?, last_name = ?, street = ?, house_number = ?, postal_code = ?, city = ?, category = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                data["first_name"], data["last_name"], data["street"], data["house_number"],
                data["postal_code"], data["city"], data["category"], updated_at, address_id,
            ),
        )
        connection.execute("DELETE FROM christmas_cards WHERE address_id = ?", (address_id,))
        for year in years:
            connection.execute(
                "INSERT INTO christmas_cards(address_id, year, created_at, created_by) VALUES (?, ?, ?, ?)",
                (address_id, year, updated_at, actor[:150]),
            )

    def create_address(self, data, actor):
        with self.connection() as connection:
            now = utc_now()
            address_id = self.insert_address(connection, data, actor, now)
            self.record_activity(connection, "created", address_id, f"{display_name(data)} toegevoegd", actor, now)
            return self.get_in_connection(connection, address_id)

    def update_address(self, address_id, data, actor):
        with self.connection() as connection:
            self.get_in_connection(connection, address_id)
            now = utc_now()
            self.update_in_connection(connection, address_id, data, actor, now)
            self.record_activity(connection, "updated", address_id, f"{display_name(data)} bijgewerkt", actor, now)
            return self.get_in_connection(connection, address_id)

    def delete_address(self, address_id, actor):
        with self.connection() as connection:
            address = self.get_in_connection(connection, address_id)
            name = display_name(address)
            connection.execute("DELETE FROM addresses WHERE id = ?", (address_id,))
            self.record_activity(connection, "deleted", None, f"{name} verwijderd", actor)

    def set_christmas_year(self, address_id, year, present, actor):
        with self.connection() as connection:
            address = self.get_in_connection(connection, address_id)
            now = utc_now()
            if present:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO christmas_cards(address_id, year, created_at, created_by) VALUES (?, ?, ?, ?)",
                    (address_id, year, now, actor[:150]),
                )
                action = "christmas_card_added"
                summary = f"Kerstkaart {year} voor {display_name(address)} als verstuurd gemarkeerd"
            else:
                cursor = connection.execute(
                    "DELETE FROM christmas_cards WHERE address_id = ? AND year = ?",
                    (address_id, year),
                )
                action = "christmas_card_removed"
                summary = f"Markering kerstkaart {year} voor {display_name(address)} verwijderd"
            if cursor.rowcount:
                connection.execute("UPDATE addresses SET updated_at = ? WHERE id = ?", (now, address_id))
                self.record_activity(connection, action, address_id, summary, actor, now)
            return self.get_in_connection(connection, address_id)

    def list_activities(self, limit=30):
        limit = max(1, min(limit, 100))
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM activities ORDER BY created_at DESC, id DESC"
            ).fetchall()
        groups = group_activities(rows)
        return [activity_group_dict(group) for group in groups[:limit]]

    def count_activities(self):
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT id, actor, action, created_at FROM activities ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return len(group_activities(rows))

    def find_import_match(self, connection, data):
        if data.get("id"):
            row = connection.execute("SELECT * FROM addresses WHERE id = ?", (data["id"],)).fetchone()
            if row is not None:
                return row
        return connection.execute(
            """
            SELECT * FROM addresses
            WHERE first_name COLLATE NOCASE = ? AND last_name COLLATE NOCASE = ?
              AND street COLLATE NOCASE = ? AND house_number COLLATE NOCASE = ?
              AND postal_code COLLATE NOCASE = ? AND city COLLATE NOCASE = ?
            ORDER BY id LIMIT 1
            """,
            (
                data["first_name"], data["last_name"], data["street"], data["house_number"],
                data["postal_code"], data["city"],
            ),
        ).fetchone()

    def import_addresses(self, entries, actor):
        created = 0
        updated = 0
        with self.connection() as connection:
            now = utc_now()
            for data in entries:
                match = self.find_import_match(connection, data)
                if match is None:
                    self.insert_address(connection, data, actor, now)
                    created += 1
                else:
                    self.update_in_connection(connection, match["id"], data, actor, now, merge_years=True)
                    updated += 1
            self.record_activity(
                connection,
                "imported",
                None,
                f"{len(entries)} adressen geïmporteerd ({created} nieuw, {updated} bijgewerkt)",
                actor,
                now,
            )
        return {"received": len(entries), "created": created, "updated": updated}
