import base64
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from server.app import Config, create_server
from server.db import Database
from server.push import PushService, normalize_push_subscription
from server.validation import normalize_address

ROOT = Path(__file__).resolve().parent.parent


def encode_key(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def browser_subscription(endpoint="https://push.example.com/test", public_point=None):
    return {
        "endpoint": endpoint,
        "keys": {
            "p256dh": encode_key(public_point or b"\x04" + bytes(64)),
            "auth": encode_key(bytes(range(16))),
        },
    }


class PushServiceTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.tempdir.name) / "push.db")
        self.config = Config(vapid_subject="mailto:test@example.com")
        self.calls = []
        self.service = PushService(self.config, self.database, sender=self.record)

    def tearDown(self):
        self.tempdir.cleanup()

    def record(self, **kwargs):
        self.calls.append(kwargs)
        return {"status": "ok"}

    def save_subscription(self, debug=True, endpoint="https://push.example.com/test"):
        data = normalize_push_subscription(browser_subscription(endpoint), "Europe/Amsterdam")
        return self.database.save_push_subscription(data, "local", "Sam", debug)

    def test_vapid_keys_are_persistent_and_public_key_is_uncompressed(self):
        private_key = self.service.private_key
        public_key = self.service.public_key
        restarted = PushService(self.config, self.database, sender=self.record)
        self.assertEqual(restarted.private_key, private_key)
        self.assertEqual(restarted.public_key, public_key)
        decoded = base64.urlsafe_b64decode(public_key + "=" * (-len(public_key) % 4))
        self.assertEqual(len(decoded), 65)
        self.assertEqual(decoded[0], 4)
        self.assertNotEqual(public_key, private_key)

    def test_debug_send_is_immediate_then_repeats_after_five_minutes(self):
        saved = self.save_subscription()
        self.assertTrue(saved["debugEnabled"])
        now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        result = self.service.send_due(now)
        self.assertEqual(result, {"attempted": 1, "sent": 1})
        self.assertEqual(len(self.calls), 1)
        payload = json.loads(self.calls[0]["data"])
        self.assertEqual(payload["title"], "Adressen debug")
        self.assertIn("13:00:00", payload["body"])
        self.assertIn("Europe/Amsterdam", payload["body"])
        self.assertEqual(payload["data"]["url"], "/")
        self.assertEqual(self.calls[0]["ttl"], 300)
        self.assertEqual(
            self.calls[0]["vapid_claims"], {"sub": "mailto:test@example.com"}
        )
        self.assertEqual(
            self.service.send_due(now + timedelta(minutes=4, seconds=59)),
            {"attempted": 0, "sent": 0},
        )
        self.assertEqual(
            self.service.send_due(now + timedelta(minutes=5)),
            {"attempted": 1, "sent": 1},
        )
        self.assertEqual(len(self.calls), 2)

    def test_disabling_and_deleting_stop_future_sends(self):
        data = normalize_push_subscription(browser_subscription(), "Europe/Amsterdam")
        self.database.save_push_subscription(data, "local", "Sam", True)
        disabled = self.database.save_push_subscription(data, "local", "Sam", False)
        self.assertFalse(disabled["debugEnabled"])
        self.assertEqual(
            self.service.status(disabled),
            {"subscribed": True, "debugEnabled": False, "nextTestAt": None},
        )
        now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.service.send_due(now)["attempted"], 0)
        self.assertFalse(self.database.delete_push_subscription(data["endpoint"], "other"))
        self.assertTrue(self.database.delete_push_subscription(data["endpoint"], "local"))
        self.assertIsNone(self.database.get_push_subscription(data["endpoint"], "local"))

    def test_expired_subscription_is_removed(self):
        saved = self.save_subscription()
        def expired(**kwargs):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))
        self.service.sender = expired
        now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.service.send_due(now), {"attempted": 1, "sent": 0})
        self.assertIsNone(self.database.get_push_subscription(saved["endpoint"], "local"))

    def test_failed_send_is_not_retried_in_a_tight_loop(self):
        self.save_subscription()
        def failed(**kwargs):
            raise RuntimeError("temporary")
        self.service.sender = failed
        now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.service.send_due(now), {"attempted": 1, "sent": 0})
        self.assertEqual(self.service.send_due(now + timedelta(seconds=10))["attempted"], 0)

    def test_subscription_validation_rejects_unsafe_or_invalid_values(self):
        invalid = [
            (browser_subscription("http://push.example.com/test"), "UTC"),
            (browser_subscription("https://127.0.0.1/test"), "UTC"),
            (browser_subscription(), "Invalid/Zone"),
        ]
        short_auth = browser_subscription()
        short_auth["keys"]["auth"] = encode_key(b"short")
        invalid.append((short_auth, "UTC"))
        for subscription, time_zone in invalid:
            with self.subTest(subscription=subscription, time_zone=time_zone):
                with self.assertRaises(ValueError):
                    normalize_push_subscription(subscription, time_zone)

    def test_payload_is_encrypted_locally_with_real_webpush_crypto(self):
        private_key = ec.generate_private_key(ec.SECP256R1())
        public_point = private_key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        data = normalize_push_subscription(
            browser_subscription(public_point=public_point), "Europe/Amsterdam"
        )
        saved = self.database.save_push_subscription(data, "local", "Sam", True)
        self.service.sender = lambda **kwargs: webpush(**kwargs, curl=True)
        previous_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            try:
                result = self.service.send(
                    saved, datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
                )
            finally:
                os.chdir(previous_directory)
        self.assertIn("curl", result.lower())
        self.assertIn("push.example.com", result)


class PushEventTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.tempdir.name) / "events.db")
        self.config = Config(vapid_subject="mailto:test@example.com")
        self.calls = []
        self.service = PushService(self.config, self.database, sender=self.record)
        self.save_subscription("https://push.example.com/sam", "sam", False)
        self.save_subscription("https://push.example.com/alex", "alex", True)

    def tearDown(self):
        self.tempdir.cleanup()

    def record(self, **kwargs):
        self.calls.append(kwargs)
        return {"status": "ok"}

    def save_subscription(self, endpoint, owner, debug):
        data = normalize_push_subscription(browser_subscription(endpoint), "Europe/Amsterdam")
        return self.database.save_push_subscription(data, owner, owner.title(), debug)

    def address(self, first_name="Jan", last_name="Jansen", years=None):
        return normalize_address({
            "firstName": first_name,
            "lastName": last_name,
            "city": "Amsterdam",
            "christmasYears": years or [],
        })

    def clear_events(self):
        with self.database.connection() as connection:
            connection.execute("DELETE FROM push_events")

    def payloads(self):
        return [json.loads(call["data"]) for call in self.calls]

    def test_address_changes_are_sent_to_every_subscription(self):
        data = self.address()
        created = self.database.create_address(data, "Sam")
        data["city"] = "Utrecht"
        self.database.update_address(created["id"], data, "Alex")
        self.database.delete_address(created["id"], "Sam")
        result = self.service.send_event_notifications(
            datetime.now(timezone.utc) + timedelta(seconds=1)
        )
        self.assertEqual(result, {"events": 3, "attempted": 6, "sent": 6})
        self.assertEqual(
            [payload["title"] for payload in self.payloads()],
            ["Adres toegevoegd"] * 2 + ["Adres gewijzigd"] * 2 + ["Adres verwijderd"] * 2,
        )
        for index in (0, 2, 4):
            endpoints = {
                self.calls[index]["subscription_info"]["endpoint"],
                self.calls[index + 1]["subscription_info"]["endpoint"],
            }
            self.assertEqual(endpoints, {
                "https://push.example.com/sam",
                "https://push.example.com/alex",
            })
        self.assertIn("Jan Jansen", self.payloads()[0]["body"])
        self.assertIn("Sam", self.payloads()[0]["body"])
        self.assertIn("Alex", self.payloads()[2]["body"])
        self.assertEqual(self.database.list_push_events("address"), [])

    def test_import_sends_one_summary_and_queues_new_card_years(self):
        entries = [
            self.address("Jan", "Jansen", [2026]),
            self.address("Alex", "Bakker"),
        ]
        result = self.database.import_addresses(entries, "Sam")
        self.assertEqual(result, {"received": 2, "created": 2, "updated": 0})
        events = self.database.list_push_events("address")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "imported")
        self.assertEqual(len(self.database.list_push_events("christmas_card")), 1)
        delivery = self.service.send_event_notifications(
            datetime.now(timezone.utc) + timedelta(seconds=1)
        )
        self.assertEqual(delivery, {"events": 1, "attempted": 2, "sent": 2})
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.payloads()[0]["title"], "Adressen geïmporteerd")
        self.assertIn("2 adressen geïmporteerd (2 nieuw, 0 bijgewerkt)", self.payloads()[0]["body"])
        self.assertEqual(len(self.database.list_push_events("christmas_card")), 1)

    def test_card_marks_are_batched_after_one_hour_with_unique_address_count(self):
        first = self.database.create_address(self.address("Jan", "Jansen"), "Sam")
        second = self.database.create_address(self.address("Alex", "Bakker"), "Sam")
        self.clear_events()
        self.database.set_christmas_year(first["id"], 2026, True, "Sam")
        self.database.set_christmas_year(first["id"], 2026, True, "Sam")
        self.database.set_christmas_year(second["id"], 2026, True, "Alex")
        self.assertEqual(len(self.database.list_push_events("christmas_card")), 2)
        with self.database.connection() as connection:
            connection.execute(
                """
                UPDATE push_events SET created_at = CASE address_id
                    WHEN ? THEN '2026-01-15T12:00:00Z'
                    ELSE '2026-01-15T12:30:00Z'
                END
                WHERE event_type = 'christmas_card'
                """,
                (first["id"],),
            )
        before = self.service.send_event_notifications(
            datetime(2026, 1, 15, 12, 59, tzinfo=timezone.utc)
        )
        self.assertEqual(before, {"events": 0, "attempted": 0, "sent": 0})
        self.assertEqual(self.calls, [])
        due = self.service.send_event_notifications(
            datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(due, {"events": 1, "attempted": 2, "sent": 2})
        self.assertEqual(len(self.calls), 2)
        for payload in self.payloads():
            self.assertEqual(payload["title"], "Kerstkaarten verstuurd")
            self.assertIn("Bij 2 adressen zijn kerstkaarten", payload["body"])
        self.assertEqual(self.database.list_push_events("christmas_card"), [])

    def test_unmark_and_delete_cancel_pending_card_events(self):
        address = self.database.create_address(self.address(), "Sam")
        self.clear_events()
        self.database.set_christmas_year(address["id"], 2026, True, "Sam")
        self.assertEqual(len(self.database.list_push_events("christmas_card")), 1)
        self.database.set_christmas_year(address["id"], 2026, False, "Sam")
        self.assertEqual(self.database.list_push_events("christmas_card"), [])
        self.database.set_christmas_year(address["id"], 2026, True, "Sam")
        self.database.delete_address(address["id"], "Sam")
        self.assertEqual(self.database.list_push_events("christmas_card"), [])


class PushApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.config = Config(
            host="127.0.0.1",
            port=0,
            database_path=str(Path(self.tempdir.name) / "api.db"),
            public_dir=ROOT / "public",
            auth_mode="none",
            vapid_subject="mailto:test@example.com",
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

    def request(self, method, path, payload=None):
        headers = {"X-User-Name": "Testgebruiker"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_push_config_subscription_status_and_delete(self):
        status, config = self.request("GET", "/api/push/config")
        self.assertEqual(status, 200)
        self.assertTrue(config["publicKey"])
        self.assertFalse(config["subscribed"])
        self.assertFalse(config["debugEnabled"])
        self.assertNotIn("privateKey", config)
        subscription = browser_subscription()
        status, error = self.request("PUT", "/api/push/subscription", {
            "subscription": browser_subscription("http://push.example.com/test"),
            "debug": True,
            "timeZone": "UTC",
        })
        self.assertEqual(status, 400)
        self.assertIn("HTTPS", error["error"])
        status, saved = self.request("PUT", "/api/push/subscription", {
            "subscription": subscription,
            "debug": True,
            "timeZone": "Europe/Amsterdam",
        })
        self.assertEqual(status, 200)
        self.assertTrue(saved["subscribed"])
        self.assertTrue(saved["debugEnabled"])
        self.assertIsNotNone(saved["nextTestAt"])
        query = urlencode({"endpoint": subscription["endpoint"]})
        status, current = self.request("GET", f"/api/push/config?{query}")
        self.assertEqual(status, 200)
        self.assertTrue(current["subscribed"])
        self.assertTrue(current["debugEnabled"])
        status, deleted = self.request("DELETE", "/api/push/subscription", {
            "endpoint": subscription["endpoint"],
        })
        self.assertEqual(status, 200)
        self.assertFalse(deleted["subscribed"])
        self.assertFalse(deleted["debugEnabled"])
        status, current = self.request("GET", f"/api/push/config?{query}")
        self.assertEqual(status, 200)
        self.assertFalse(current["subscribed"])
        self.assertFalse(current["debugEnabled"])


class PushUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
        cls.sw = (ROOT / "public" / "sw.js").read_text(encoding="utf-8")

    def test_settings_contain_general_and_debug_push_options(self):
        settings = self.html.split('id="view-settings"', 1)[1].split("</main>", 1)[0]
        self.assertIn('id="push-heading"', settings)
        self.assertIn('id="push-enabled" type="checkbox"', settings)
        self.assertIn('id="push-debug" type="checkbox" disabled', settings)
        self.assertIn('id="push-status"', settings)
        self.assertIn('id="push-debug-status"', settings)
        self.assertIn("toegevoegd, gewijzigd of verwijderd", settings)
        self.assertIn("een uur na de eerste markering", settings)
        self.assertIn("aantal adressen", settings)
        self.assertIn("elke 5 minuten", settings)
        self.assertLess(settings.index('id="theme-select"'), settings.index('id="push-enabled"'))
        self.assertLess(settings.index('id="push-enabled"'), settings.index('id="push-debug"'))
        self.assertLess(settings.index('id="push-debug"'), settings.index('class="transfer-grid"'))

    def test_browser_requests_permission_and_manages_server_subscription(self):
        self.assertIn("Notification.requestPermission()", self.js)
        self.assertIn("registration.pushManager.subscribe({", self.js)
        self.assertIn("userVisibleOnly: true", self.js)
        self.assertIn("applicationServerKey: urlBase64ToUint8Array(config.publicKey)", self.js)
        self.assertIn('method: "PUT"', self.js)
        self.assertIn('method: "DELETE"', self.js)
        self.assertIn('timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"', self.js)
        self.assertIn('byId("push-enabled").addEventListener("change", setPushEnabled)', self.js)
        self.assertIn('byId("push-debug").addEventListener("change", setPushDebug)', self.js)
        self.assertIn("await loadPushSettings();", self.js)
        self.assertIn("body: pushSubscriptionBody(subscription, enabled)", self.js)

    def test_service_worker_displays_push_and_opens_app_on_click(self):
        self.assertIn('self.addEventListener("push", event => {', self.sw)
        self.assertIn("self.registration.showNotification(", self.sw)
        self.assertIn('self.addEventListener("notificationclick", event => {', self.sw)
        self.assertIn("self.clients.openWindow(target)", self.sw)
        self.assertIn("client.focus()", self.sw)


if __name__ == "__main__":
    unittest.main()
