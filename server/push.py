import base64
import binascii
import ipaddress
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

PUSH_INTERVAL = timedelta(minutes=5)
CARD_BATCH_INTERVAL = timedelta(hours=1)
NOTIFICATION_TTL = 24 * 60 * 60


def iso_timestamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def decode_base64url(value, expected_length, label):
    if not isinstance(value, str) or not value or len(value) > 200:
        raise ValueError(f"Ongeldige {label} in het pushabonnement.")
    try:
        decoded = base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as error:
        raise ValueError(f"Ongeldige {label} in het pushabonnement.") from error
    if len(decoded) != expected_length:
        raise ValueError(f"Ongeldige {label} in het pushabonnement.")
    return decoded


def normalize_push_subscription(subscription, time_zone):
    if not isinstance(subscription, dict):
        raise ValueError("Geef een geldig pushabonnement op.")
    endpoint = subscription.get("endpoint")
    keys = subscription.get("keys")
    if not isinstance(endpoint, str) or len(endpoint) > 4096 or not isinstance(keys, dict):
        raise ValueError("Geef een geldig pushabonnement op.")
    try:
        parsed = urlsplit(endpoint)
        port = parsed.port
        hostname = parsed.hostname
    except ValueError as error:
        raise ValueError("Ongeldige endpoint in het pushabonnement.") from error
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        raise ValueError("De push-endpoint moet een beveiligde HTTPS-URL zijn.")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValueError("De push-endpoint moet een publieke HTTPS-URL zijn.")
    p256dh = decode_base64url(keys.get("p256dh"), 65, "p256dh-sleutel")
    if p256dh[0] != 4:
        raise ValueError("Ongeldige p256dh-sleutel in het pushabonnement.")
    decode_base64url(keys.get("auth"), 16, "auth-sleutel")
    if not isinstance(time_zone, str):
        raise ValueError("Ongeldige tijdzone.")
    try:
        ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Ongeldige tijdzone.") from error
    return {
        "endpoint": endpoint,
        "p256dh": keys["p256dh"],
        "auth": keys["auth"],
        "time_zone": time_zone,
    }


def push_owner(actor):
    if actor["authMode"] == "tailscale":
        return actor["login"].casefold()
    return "local"


def generate_vapid_keys():
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_der = private_key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    private_encoded = base64.urlsafe_b64encode(private_der).rstrip(b"=").decode("ascii")
    public_point = private_key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    public_key = base64.urlsafe_b64encode(public_point).rstrip(b"=").decode("ascii")
    return private_encoded, public_key


class PushService:
    def __init__(self, config, database, sender=None):
        self.config = config
        self.database = database
        self.sender = sender or webpush
        if not config.vapid_subject.startswith(("mailto:", "https://")):
            raise ValueError("VAPID_SUBJECT moet met mailto: of https:// beginnen.")
        self.private_key = database.get_setting("vapid_private_key")
        self.public_key = database.get_setting("vapid_public_key")
        if not self.private_key or not self.public_key:
            self.private_key, self.public_key = generate_vapid_keys()
            database.set_setting("vapid_private_key", self.private_key)
            database.set_setting("vapid_public_key", self.public_key)

    def status(self, subscription, now=None):
        now = now or datetime.now(timezone.utc)
        if not subscription:
            return {"subscribed": False, "debugEnabled": False, "nextTestAt": None}
        if not subscription["debugEnabled"]:
            return {"subscribed": True, "debugEnabled": False, "nextTestAt": None}
        last_attempt = subscription["lastAttemptAt"]
        if last_attempt is None:
            next_test = now
        else:
            previous = datetime.fromisoformat(last_attempt.replace("Z", "+00:00"))
            next_test = previous + PUSH_INTERVAL
        return {
            "subscribed": True,
            "debugEnabled": True,
            "nextTestAt": iso_timestamp(next_test),
        }

    def send_payload(self, subscription, payload, ttl):
        data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return self.sender(
            subscription_info={
                "endpoint": subscription["endpoint"],
                "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
            },
            data=data,
            vapid_private_key=self.private_key,
            vapid_claims={"sub": self.config.vapid_subject},
            timeout=10,
            ttl=ttl,
        )

    def debug_payload(self, subscription, now):
        local_time = now.astimezone(ZoneInfo(subscription["timeZone"]))
        return {
            "title": "Adressen debug",
            "body": f"Test pushbericht om {local_time:%H:%M:%S} ({subscription['timeZone']})",
            "icon": "/icon-192.png",
            "tag": "adressen-debug",
            "data": {"url": "/", "sentAt": iso_timestamp(now)},
        }

    def send(self, subscription, now):
        return self.send_payload(
            subscription,
            self.debug_payload(subscription, now),
            int(PUSH_INTERVAL.total_seconds()),
        )

    def deliver(self, subscription, payload, ttl, label):
        try:
            self.send_payload(subscription, payload, ttl)
            return True
        except WebPushException as error:
            if error.status_code in (404, 410):
                self.database.delete_push_subscription(
                    subscription["endpoint"], subscription["owner"]
                )
            sys.stderr.write(f"{label} mislukt met status {error.status_code or 'onbekend'}.\n")
        except Exception as error:
            sys.stderr.write(f"{label} mislukt: {type(error).__name__}.\n")
        return False

    def send_due(self, now=None):
        now = now or datetime.now(timezone.utc)
        due = self.database.list_due_push_subscriptions(iso_timestamp(now - PUSH_INTERVAL))
        sent = 0
        for subscription in due:
            self.database.mark_push_attempt(subscription["endpoint"], iso_timestamp(now))
            if self.deliver(
                subscription,
                self.debug_payload(subscription, now),
                int(PUSH_INTERVAL.total_seconds()),
                "Test-push",
            ):
                sent += 1
        return {"attempted": len(due), "sent": sent}

    def send_to_all(self, payload):
        subscriptions = self.database.list_push_subscriptions()
        sent = 0
        for subscription in subscriptions:
            if self.deliver(subscription, payload, NOTIFICATION_TTL, "Pushmelding"):
                sent += 1
        return {"attempted": len(subscriptions), "sent": sent}

    def address_payload(self, event, now):
        titles = {
            "created": "Adres toegevoegd",
            "updated": "Adres gewijzigd",
            "deleted": "Adres verwijderd",
            "imported": "Adressen geïmporteerd",
        }
        verbs = {"created": "toegevoegd", "updated": "gewijzigd", "deleted": "verwijderd"}
        action = event["action"]
        if action == "imported":
            body = f"{event['actor']}: {event['addressName']}."
        else:
            body = f"{event['addressName']} — {verbs[action]} door {event['actor']}."
        return {
            "title": titles[action],
            "body": body,
            "icon": "/icon-192.png",
            "tag": f"adressen-address-{event['id']}",
            "data": {"url": "/", "eventId": event["id"], "sentAt": iso_timestamp(now)},
        }

    def send_address_events(self, now):
        events = self.database.list_push_events("address", iso_timestamp(now))
        result = {"events": 0, "attempted": 0, "sent": 0}
        for event in events:
            delivery = self.send_to_all(self.address_payload(event, now))
            self.database.delete_push_events([event["id"]])
            result["events"] += 1
            result["attempted"] += delivery["attempted"]
            result["sent"] += delivery["sent"]
        return result

    def christmas_card_payload(self, events, now):
        count = len({event["addressId"] for event in events})
        noun = "adres" if count == 1 else "adressen"
        verb = "is" if count == 1 else "zijn"
        noun_card = "een kerstkaart" if count == 1 else "kerstkaarten"
        return {
            "title": "Kerstkaarten verstuurd",
            "body": f"Bij {count} {noun} {verb} {noun_card} als verstuurd gemarkeerd.",
            "icon": "/icon-192.png",
            "tag": "adressen-christmas-cards",
            "data": {
                "url": "/",
                "eventIds": [event["id"] for event in events],
                "sentAt": iso_timestamp(now),
            },
        }

    def send_christmas_card_batch(self, now):
        events = self.database.list_christmas_card_batch(
            iso_timestamp(now - CARD_BATCH_INTERVAL)
        )
        if not events:
            return {"events": 0, "attempted": 0, "sent": 0}
        delivery = self.send_to_all(self.christmas_card_payload(events, now))
        self.database.delete_push_events([event["id"] for event in events])
        return {
            "events": 1,
            "attempted": delivery["attempted"],
            "sent": delivery["sent"],
        }

    def send_event_notifications(self, now=None):
        now = now or datetime.now(timezone.utc)
        addresses = self.send_address_events(now)
        cards = self.send_christmas_card_batch(now)
        return {
            key: addresses[key] + cards[key]
            for key in ("events", "attempted", "sent")
        }

    def send_pending(self, now=None):
        now = now or datetime.now(timezone.utc)
        return {
            "debug": self.send_due(now),
            "events": self.send_event_notifications(now),
        }


class PushScheduler:
    def __init__(self, service, poll_seconds=15):
        self.service = service
        self.poll_seconds = poll_seconds
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run, name="push-notifications", daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.service.send_pending()
            except Exception as error:
                sys.stderr.write(f"Pushplanner mislukt: {type(error).__name__}.\n")
            self.stop_event.wait(self.poll_seconds)

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=5)
