import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server.app import Config, create_server
from server.db import Database, NotFoundError
from server.formats import addresses_to_text, addresses_to_xlsx, parse_import_text
from server.validation import normalize_address

ROOT = Path(__file__).resolve().parent.parent


class ValidationAndFormatTests(unittest.TestCase):
    def test_dutch_and_camel_case_fields_are_normalized(self):
        address = normalize_address({
            "voornaam": "Jan",
            "achternaam": "Jansen",
            "straat_huisnummer": "Dorpsstraat 12A",
            "postcode": "1234 AB",
            "plaats": "Amsterdam",
            "categorie": "familie",
            "kerstkaartjaren": "2024, 2025;2024",
        })
        self.assertEqual(address["first_name"], "Jan")
        self.assertEqual(address["last_name"], "Jansen")
        self.assertEqual(address["street"], "Dorpsstraat")
        self.assertEqual(address["house_number"], "12A")
        self.assertEqual(address["category"], "familie")
        self.assertEqual(address["christmas_years"], [2024, 2025])

    def test_camel_case_export_can_be_imported(self):
        address = normalize_address({
            "firstName": "Sam",
            "lastName": "de Vries",
            "houseNumber": "8",
            "postalCode": "3456 CD",
            "category": "Vrienden/collega's",
            "christmasYears": [2026],
        })
        self.assertEqual(address["first_name"], "Sam")
        self.assertEqual(address["house_number"], "8")
        self.assertEqual(address["category"], "vrienden")
        self.assertEqual(address["christmas_years"], [2026])

    def test_name_years_and_category_are_validated(self):
        with self.assertRaises(ValueError):
            normalize_address({"city": "Amsterdam"})
        with self.assertRaises(ValueError):
            normalize_address({"firstName": "Jan", "christmasYears": "20x4"})
        with self.assertRaises(ValueError):
            normalize_address({"firstName": "Jan", "christmasYears": [1800]})
        with self.assertRaises(ValueError):
            normalize_address({"firstName": "Jan", "category": "onbekend"})
        self.assertEqual(normalize_address({"firstName": "Jan"})["category"], "overig")

    def test_text_export_is_card_format_without_labels(self):
        original = {
            "id": 4,
            "firstName": "Jan",
            "lastName": "Jansen",
            "street": "Dorpsstraat",
            "houseNumber": "12",
            "postalCode": "1234 AB",
            "city": "Amsterdam",
            "category": "familie",
            "christmasYears": [2024, 2025],
        }
        text = addresses_to_text([original])
        self.assertEqual(text, "Jan Jansen\nDorpsstraat 12\n1234 AB Amsterdam")
        self.assertNotIn("Voornaam:", text)
        self.assertNotIn("Categorie:", text)
        self.assertNotIn("Kerstkaartjaren:", text)
        self.assertNotIn("familie", text)
        self.assertNotIn("2024", text)

    def test_xlsx_export_is_a_valid_zip_with_address_data(self):
        import zipfile
        address = {
            "id": 2,
            "firstName": "Sam",
            "lastName": "de Vries",
            "street": "Lange Laan",
            "houseNumber": "8",
            "postalCode": "3456 CD",
            "city": "Utrecht",
            "category": "vrienden",
            "christmasYears": [2025, 2026],
        }
        data = addresses_to_xlsx([address])
        self.assertEqual(data[:2], b"PK")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("Sam", sheet)
        self.assertIn("de Vries", sheet)
        self.assertIn("Utrecht", sheet)
        self.assertIn("2025;2026", sheet)
        self.assertIn("Voornaam", sheet)
        self.assertIn("Kerstkaartjaren", sheet)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.tempdir.name) / "adressen.db")
        self.address = normalize_address({
            "firstName": "Jan",
            "lastName": "Jansen",
            "street": "Dorpsstraat",
            "houseNumber": "12",
            "postalCode": "1234 AB",
            "city": "Amsterdam",
            "category": "familie",
            "christmasYears": [2024],
        })

    def tearDown(self):
        self.tempdir.cleanup()

    def test_create_update_cards_and_activities(self):
        created = self.database.create_address(self.address, "Sam")
        self.assertEqual(created["category"], "familie")
        self.assertEqual(created["christmasYears"], [2024])
        updated = self.database.set_christmas_year(created["id"], 2025, True, "Alex")
        self.assertEqual(updated["christmasYears"], [2024, 2025])
        self.assertIn("markeerde kerstkaart 2025 voor Jan Jansen als verstuurd", self.database.list_activities()[0]["summary"])
        updated = self.database.set_christmas_year(created["id"], 2024, False, "Alex")
        self.assertEqual(updated["christmasYears"], [2025])
        activities = self.database.list_activities()
        self.assertEqual(activities[0]["action"], "christmas_card_removed")
        self.assertEqual(activities[0]["actor"], "Alex")
        self.assertIn("verwijderde de markering voor kerstkaart 2024 van Jan Jansen", activities[0]["summary"])
        self.database.delete_address(created["id"], "Sam")
        with self.assertRaises(NotFoundError):
            self.database.get_address(created["id"])
        self.assertEqual(self.database.list_activities()[0]["action"], "deleted")

    def test_accidental_card_toggle_is_hidden_from_new_and_existing_activities(self):
        data = dict(self.address)
        data["christmas_years"] = []
        with patch("server.db.utc_now", return_value="2026-04-10T09:00:00Z"):
            created = self.database.create_address(data, "Sam")
        with patch(
            "server.db.utc_now",
            side_effect=["2026-04-10T09:01:00Z", "2026-04-10T09:02:00Z"],
        ):
            self.database.set_christmas_year(created["id"], 2025, True, "Sam")
            self.database.set_christmas_year(created["id"], 2025, False, "Sam")
        self.assertEqual(
            [activity["action"] for activity in self.database.list_activities()],
            ["created"],
        )
        self.assertEqual(self.database.count_activities(), 1)

        with self.database.connection() as connection:
            self.database.record_activity(
                connection,
                "christmas_card_added",
                created["id"],
                "Kerstkaart 2024 voor Jan Jansen als verstuurd gemarkeerd",
                "Sam",
                "2026-04-10T10:00:00Z",
            )
            self.database.record_activity(
                connection,
                "christmas_card_removed",
                created["id"],
                "Markering kerstkaart 2024 voor Jan Jansen verwijderd",
                "Sam",
                "2026-04-10T10:01:00Z",
            )
        self.assertEqual(
            [activity["action"] for activity in self.database.list_activities()],
            ["created"],
        )
        self.assertEqual(self.database.count_activities(), 1)

    def test_card_reversal_filter_respects_time_and_actor(self):
        with self.database.connection() as connection:
            for action, summary, actor, created_at in (
                (
                    "christmas_card_added",
                    "Kerstkaart 2024 voor Jan Jansen als verstuurd gemarkeerd",
                    "Sam",
                    "2026-04-10T09:00:00Z",
                ),
                (
                    "christmas_card_removed",
                    "Markering kerstkaart 2024 voor Jan Jansen verwijderd",
                    "Sam",
                    "2026-04-10T09:06:00Z",
                ),
                (
                    "christmas_card_added",
                    "Kerstkaart 2025 voor Jan Jansen als verstuurd gemarkeerd",
                    "Sam",
                    "2026-04-10T10:00:00Z",
                ),
                (
                    "christmas_card_removed",
                    "Markering kerstkaart 2025 voor Jan Jansen verwijderd",
                    "Alex",
                    "2026-04-10T10:01:00Z",
                ),
            ):
                self.database.record_activity(
                    connection, action, None, summary, actor, created_at
                )
        activities = self.database.list_activities()
        self.assertEqual(len(activities), 3)
        self.assertEqual(sum(activity["count"] for activity in activities), 4)
        self.assertEqual(self.database.count_activities(), 3)

    def test_activities_group_by_actor_action_and_24_hour_window(self):
        with self.database.connection() as connection:
            self.database.record_activity(
                connection, "updated", None, "Piet Bakker bijgewerkt", "Cristine", "2026-04-10T09:00:00Z"
            )
            self.database.record_activity(
                connection, "updated", None, "Jan Jansen bijgewerkt", "Cristine", "2026-04-10T10:00:00Z"
            )
            self.database.record_activity(
                connection, "created", None, "Jan Jansen toegevoegd", "Cristine", "2026-04-10T11:00:00Z"
            )
            self.database.record_activity(
                connection, "updated", None, "Jan Jansen bijgewerkt", "Sam", "2026-04-10T12:00:00Z"
            )
            self.database.record_activity(
                connection, "updated", None, "Jan Jansen bijgewerkt", "Cristine", "2026-04-11T11:00:00Z"
            )
        activities = self.database.list_activities()
        self.assertEqual(len(activities), 4)
        self.assertEqual(self.database.count_activities(), 4)
        group = next(
            activity for activity in activities
            if activity["actor"] == "Cristine"
            and activity["action"] == "updated"
            and activity["createdAt"].startswith("2026-04-10")
        )
        self.assertEqual(group["count"], 2)
        self.assertEqual(group["summary"], "paste de adressen aan van Jan Jansen en Piet Bakker")
        self.assertEqual(group["createdAt"], "2026-04-10T10:00:00Z")

    def test_activities_group_across_midnight_within_24_hours(self):
        with self.database.connection() as connection:
            self.database.record_activity(
                connection, "updated", None, "Jan Jansen bijgewerkt", "Cristine", "2026-04-10T23:30:00Z"
            )
            self.database.record_activity(
                connection, "updated", None, "Piet Bakker bijgewerkt", "Cristine", "2026-04-11T00:30:00Z"
            )
        activities = self.database.list_activities()
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities[0]["count"], 2)
        self.assertEqual(
            activities[0]["summary"],
            "paste de adressen aan van Piet Bakker en Jan Jansen",
        )

    def test_update_activities_describe_changed_fields_and_combinations(self):
        created = self.database.create_address(self.address, "Sam")
        category_update = dict(self.address)
        category_update["category"] = "vrienden"
        self.database.update_address(created["id"], category_update, "Sam")
        self.assertEqual(
            self.database.list_activities()[0]["summary"],
            "paste categorieën van Jan Jansen aan",
        )

        name_update = dict(category_update)
        name_update["first_name"] = "Janine"
        name_update["last_name"] = "de Vries"
        self.database.update_address(created["id"], name_update, "Sam")
        activity = self.database.list_activities()[0]
        self.assertEqual(activity["count"], 2)
        self.assertEqual(
            activity["summary"],
            "paste namen en categorieën van Janine de Vries aan",
        )

    def test_long_update_groups_are_shortened_after_two_addresses(self):
        with self.database.connection() as connection:
            for index, name in enumerate(("Jan Jansen", "Piet Bakker", "Kees de Vries")):
                self.database.record_activity(
                    connection,
                    "updated",
                    None,
                    f"{name} bijgewerkt",
                    "Sam",
                    f"2026-04-10T{9 + index:02d}:00:00Z",
                    ["categorieën"],
                )
        activities = self.database.list_activities()
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities[0]["count"], 3)
        self.assertEqual(
            activities[0]["summary"],
            "paste categorieën van Kees de Vries, Piet Bakker en 1 meer adres aan",
        )

    def test_card_and_import_groups_have_combined_summaries(self):
        with self.database.connection() as connection:
            self.database.record_activity(
                connection,
                "christmas_card_added",
                None,
                "Kerstkaart 2024 voor Jan Jansen als verstuurd gemarkeerd",
                "Cristine",
                "2026-04-10T09:00:00Z",
            )
            self.database.record_activity(
                connection,
                "christmas_card_added",
                None,
                "Kerstkaart 2025 voor Jan Jansen als verstuurd gemarkeerd",
                "Cristine",
                "2026-04-10T10:00:00Z",
            )
            self.database.record_activity(
                connection,
                "imported",
                None,
                "2 adressen geïmporteerd (1 nieuw, 1 bijgewerkt)",
                "Cristine",
                "2026-04-10T11:00:00Z",
            )
            self.database.record_activity(
                connection,
                "imported",
                None,
                "3 adressen geïmporteerd (2 nieuw, 1 bijgewerkt)",
                "Cristine",
                "2026-04-10T12:00:00Z",
            )
        activities = self.database.list_activities()
        self.assertEqual(len(activities), 2)
        self.assertEqual(activities[0]["count"], 2)
        self.assertEqual(activities[0]["summary"], "importeerde 5 adressen (3 nieuw, 2 bijgewerkt)")
        self.assertEqual(activities[1]["count"], 2)
        self.assertEqual(
            activities[1]["summary"],
            "markeerde kerstkaarten als verstuurd voor Jan Jansen (2025, 2024)",
        )

    def test_import_updates_duplicates_and_merges_years(self):
        created = self.database.create_address(self.address, "Sam")
        duplicate = dict(self.address)
        duplicate["category"] = "vrienden"
        duplicate["christmas_years"] = [2025]
        result = self.database.import_addresses([duplicate], "Import")
        self.assertEqual(result, {"received": 1, "created": 0, "updated": 1})
        addresses = self.database.list_addresses()
        self.assertEqual(len(addresses), 1)
        self.assertEqual(addresses[0]["id"], created["id"])
        self.assertEqual(addresses[0]["category"], "vrienden")
        self.assertEqual(addresses[0]["christmasYears"], [2024, 2025])

    def test_search_and_card_filter(self):
        self.database.create_address(self.address, "Sam")
        other = normalize_address({"firstName": "Alex", "lastName": "Bakker", "city": "Utrecht"})
        self.database.create_address(other, "Sam")
        self.assertEqual(len(self.database.list_addresses(search="amster")), 1)
        self.assertEqual(len(self.database.list_addresses(year=2024, card_status="with")), 1)
        self.assertEqual(len(self.database.list_addresses(year=2024, card_status="without")), 1)

    def test_legacy_database_adds_default_category(self):
        path = Path(self.tempdir.name) / "legacy.db"
        with sqlite3.connect(path) as connection:
            connection.executescript("""
                CREATE TABLE addresses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    first_name TEXT NOT NULL DEFAULT '',
                    last_name TEXT NOT NULL DEFAULT '',
                    street TEXT NOT NULL DEFAULT '',
                    house_number TEXT NOT NULL DEFAULT '',
                    postal_code TEXT NOT NULL DEFAULT '',
                    city TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                INSERT INTO addresses(first_name, last_name, created_at, updated_at)
                VALUES ('Jan', 'Jansen', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z');
            """)
        database = Database(path)
        address = database.get_address(1)
        self.assertEqual(address["firstName"], "Jan")
        self.assertEqual(address["category"], "overig")

    def test_legacy_activities_gain_empty_update_details(self):
        path = Path(self.tempdir.name) / "legacy-activities.db"
        with sqlite3.connect(path) as connection:
            connection.executescript("""
                CREATE TABLE activities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    address_id INTEGER,
                    summary TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                INSERT INTO activities(action, address_id, summary, actor, created_at)
                VALUES ('updated', NULL, 'Jan Jansen bijgewerkt', 'Sam', '2025-01-01T00:00:00Z');
            """)
        database = Database(path)
        with database.connection() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(activities)").fetchall()
            }
        self.assertIn("details", columns)
        self.assertEqual(
            database.list_activities()[0]["summary"],
            "paste het adres aan van Jan Jansen",
        )


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.config = Config(
            host="127.0.0.1",
            port=0,
            database_path=str(Path(self.tempdir.name) / "api.db"),
            public_dir=ROOT / "public",
            auth_mode="none",
        )
        self.server = create_server(self.config)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tempdir.cleanup()

    def request(self, method, path, payload=None, raw=None, headers=None):
        request_headers = {"X-User-Name": "Testgebruiker"}
        request_headers.update(headers or {})
        data = raw
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=data, headers=request_headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.read(), response.headers
        except HTTPError as error:
            return error.code, error.read(), error.headers

    def json_request(self, method, path, payload=None, headers=None):
        status, body, response_headers = self.request(method, path, payload=payload, headers=headers)
        return status, json.loads(body), response_headers

    def test_static_health_and_pwa_files(self):
        status, body, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("<h1>Adressen</h1>", html)
        self.assertNotIn("<h2>Adresboek</h2>", html)
        self.assertIn('id="address-list" class="address-list"', html)
        status, body, _ = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})
        status, body, headers = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["display"], "fullscreen")
        self.assertIn("Content-Security-Policy", headers)
        for path in ("/app.js?v=1.6.0", "/styles.css?v=1.6.0", "/sw.js", "/manifest.webmanifest"):
            status, _, headers = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-cache")

    def test_address_crud_and_activity_api(self):
        payload = {
            "firstName": "Jan",
            "lastName": "Jansen",
            "street": "Dorpsstraat",
            "houseNumber": "12",
            "postalCode": "1234 AB",
            "city": "Amsterdam",
            "category": "vrienden",
            "christmasYears": [2025],
        }
        status, created, _ = self.json_request("POST", "/api/addresses", payload)
        self.assertEqual(status, 201)
        address_id = created["address"]["id"]
        self.assertEqual(created["address"]["category"], "vrienden")
        status, fetched, _ = self.json_request("GET", f"/api/addresses/{address_id}")
        self.assertEqual(status, 200)
        self.assertEqual(fetched["address"]["city"], "Amsterdam")
        payload["city"] = "Haarlem"
        payload["category"] = "familie"
        status, updated, _ = self.json_request("PUT", f"/api/addresses/{address_id}", payload)
        self.assertEqual(status, 200)
        self.assertEqual(updated["address"]["city"], "Haarlem")
        self.assertEqual(updated["address"]["category"], "familie")
        payload["city"] = "Zwolle"
        status, updated, _ = self.json_request("PUT", f"/api/addresses/{address_id}", payload)
        self.assertEqual(status, 200)
        self.assertEqual(updated["address"]["city"], "Zwolle")
        status, activities, _ = self.json_request("GET", "/api/activities")
        self.assertEqual(status, 200)
        self.assertEqual(activities["activities"][0]["action"], "updated")
        self.assertEqual(activities["activities"][0]["count"], 2)
        self.assertEqual(
            activities["activities"][0]["summary"],
            "paste categorieën en adresgegevens van Jan Jansen aan",
        )
        self.assertEqual(activities["total"], 2)
        status, limited, _ = self.json_request("GET", "/api/activities?limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(limited["activities"]), 1)
        self.assertEqual(limited["total"], 2)
        status, _, _ = self.json_request("DELETE", f"/api/addresses/{address_id}")
        self.assertEqual(status, 200)
        status, _, _ = self.json_request("GET", f"/api/addresses/{address_id}")
        self.assertEqual(status, 404)

    def test_import_export_and_origin_check(self):
        text = "Voornaam: Jan\nAchternaam: Jansen\nStraat: Dorpsstraat\nHuisnummer: 12\nPostcode: 1234 AB\nPlaats: Amsterdam\nCategorie: familie\nKerstkaartjaren: 2025\n"
        status, body, _ = self.request(
            "POST", "/api/import", raw=text.encode("utf-8"), headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["created"], 1)
        status, body, headers = self.request("GET", "/api/export?format=xlsx")
        self.assertEqual(status, 200)
        self.assertEqual(body[:2], b"PK")
        self.assertIn("spreadsheetml", headers["Content-Type"])
        self.assertIn("adressen.xlsx", headers["Content-Disposition"])
        status, body, headers = self.request("GET", "/api/export?format=txt")
        self.assertEqual(status, 200)
        self.assertIn("Jan Jansen", body.decode("utf-8"))
        self.assertIn("Dorpsstraat 12", body.decode("utf-8"))
        self.assertNotIn("familie", body.decode("utf-8"))
        self.assertNotIn("Voornaam:", body.decode("utf-8"))
        self.assertIn("attachment", headers["Content-Disposition"])
        status, error, _ = self.json_request("GET", "/api/export?format=csv")
        self.assertEqual(status, 400)
        status, error, _ = self.json_request(
            "POST", "/api/addresses", {"firstName": "Alex"}, headers={"Origin": "https://evil.example"}
        )
        self.assertEqual(status, 403)
        self.assertIn("Cross-origin", error["error"])

    def test_validation_error_does_not_import_partial_data(self):
        payload = {"addresses": [{"firstName": "Jan"}, {"city": "Zonder naam"}]}
        status, error, _ = self.json_request("POST", "/api/import", payload)
        self.assertEqual(status, 400)
        self.assertIn("Adres 2", error["error"])
        status, addresses, _ = self.json_request("GET", "/api/addresses")
        self.assertEqual(status, 200)
        self.assertEqual(addresses["addresses"], [])


class TailscaleAuthTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.config = Config(
            host="127.0.0.1",
            port=0,
            database_path=str(Path(self.tempdir.name) / "auth.db"),
            public_dir=ROOT / "public",
            auth_mode="tailscale",
            allowed_users=("sam@example.com",),
            import_token="test-import-secret",
        )
        self.server = create_server(self.config)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tempdir.cleanup()

    def request(self, path, headers=None, method="GET", payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request_headers = dict(headers or {})
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=data, headers=request_headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def test_identity_headers_and_allowed_users(self):
        status, _ = self.request("/api/addresses")
        self.assertEqual(status, 401)
        status, _ = self.request("/api/addresses", {"Tailscale-User-Login": "other@example.com"})
        self.assertEqual(status, 403)
        status, body = self.request("/api/addresses", {
            "Tailscale-User-Login": "sam@example.com",
            "Tailscale-User-Name": "Sam",
        })
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["addresses"], [])

    def test_import_token_is_limited_to_import(self):
        headers = {"Authorization": "Bearer test-import-secret"}
        status, body = self.request("/api/import", headers, "POST", {"addresses": [{"firstName": "Jan"}]})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["created"], 1)
        status, _ = self.request("/api/addresses", headers)
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
