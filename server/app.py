import json
import mimetypes
import os
import sys
from dataclasses import dataclass
from email.header import decode_header
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from pywebpush import WebPushException

from .db import Database, NotFoundError
from .formats import addresses_to_text, addresses_to_xlsx, parse_import_text
from .push import PushService, normalize_push_subscription, push_owner
from .validation import normalize_address, parse_years

MAX_BODY_BYTES = 2_000_000


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8765
    database_path: str = "data/adressen.db"
    public_dir: Path = Path(__file__).resolve().parent.parent / "public"
    auth_mode: str = "none"
    allowed_users: tuple = ()
    import_token: str | None = None
    vapid_subject: str = "mailto:admin@example.com"

    @classmethod
    def from_env(cls):
        auth_mode = os.getenv("AUTH_MODE", "none").strip().lower()
        if auth_mode not in ("none", "tailscale"):
            raise ValueError("AUTH_MODE moet 'none' of 'tailscale' zijn.")
        allowed_users = tuple(
            user.strip().casefold() for user in os.getenv("ALLOWED_USERS", "").split(",") if user.strip()
        )
        import_token = os.getenv("IMPORT_TOKEN", "").strip() or None
        default_public = Path(__file__).resolve().parent.parent / "public"
        return cls(
            host=os.getenv("HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8765")),
            database_path=os.getenv("DATABASE_PATH", "data/adressen.db"),
            public_dir=Path(os.getenv("PUBLIC_DIR", str(default_public))).resolve(),
            auth_mode=auth_mode,
            allowed_users=allowed_users,
            import_token=import_token,
            vapid_subject=os.getenv("VAPID_SUBJECT", "mailto:admin@example.com").strip(),
        )


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def decode_identity(value):
    if not value:
        return ""
    decoded = []
    for part, encoding in decode_header(value):
        if isinstance(part, bytes):
            decoded.append(part.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return "".join(decoded).strip()


def parse_year(value):
    years = parse_years(value)
    if len(years) != 1:
        raise ApiError(400, "Geef precies één geldig Kerstkaartjaar op.")
    return years[0]


def make_handler(config, database, push_service):
    class AppHandler(BaseHTTPRequestHandler):
        server_version = "AdressenApp/1.0"

        def do_GET(self):
            self.handle_request()

        def do_POST(self):
            self.handle_request()

        def do_PUT(self):
            self.handle_request()

        def do_DELETE(self):
            self.handle_request()

        def log_message(self, format_string, *args):
            sys.stderr.write(
                f"{self.address_string()} - {self.command} {urlsplit(self.path).path}\n"
            )

        def end_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; manifest-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            )
            super().end_headers()

        def handle_request(self):
            try:
                parsed = urlsplit(self.path)
                if parsed.path.startswith("/api/"):
                    self.handle_api(parsed)
                elif self.command == "GET":
                    self.serve_static(parsed.path)
                else:
                    raise ApiError(405, "Methode niet toegestaan.")
            except ApiError as error:
                self.send_json(error.status, {"error": error.message})
            except NotFoundError as error:
                self.send_json(404, {"error": str(error)})
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as error:
                sys.stderr.write(
                    f"Interne fout bij {self.command} {urlsplit(self.path).path}: {type(error).__name__}\n"
                )
                self.send_json(500, {"error": "Interne serverfout."})

        def send_bytes(self, status, body, content_type, extra_headers=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_json(self, status, payload, extra_headers=None):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers = {"Cache-Control": "no-store"}
            headers.update(extra_headers or {})
            self.send_bytes(status, body, "application/json; charset=utf-8", headers)

        def read_body(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise ApiError(400, "Ongeldige Content-Length.") from error
            if length <= 0:
                raise ApiError(400, "De aanvraag bevat geen gegevens.")
            if length > MAX_BODY_BYTES:
                raise ApiError(413, "De aanvraag is te groot; maximaal 2 MB is toegestaan.")
            return self.rfile.read(length)

        def read_json(self):
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                raise ApiError(415, "Gebruik Content-Type: application/json.")
            try:
                return json.loads(self.read_body().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ApiError(400, "Ongeldige JSON in de aanvraag.") from error

        def check_origin(self):
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            if origin and host and urlsplit(origin).netloc.casefold() != host.casefold():
                raise ApiError(403, "Cross-origin wijzigverzoeken zijn niet toegestaan.")

        def authenticate(self, import_endpoint=False):
            if config.auth_mode == "tailscale":
                if import_endpoint and config.import_token:
                    authorization = self.headers.get("Authorization", "")
                    if authorization.startswith("Bearer ") and compare_digest(
                        authorization[7:], config.import_token
                    ):
                        return {"name": "Import-API", "login": "import-api", "authMode": "token"}
                login = decode_identity(self.headers.get("Tailscale-User-Login"))
                if not login:
                    raise ApiError(401, "Open de app via Tailscale Serve of gebruik een geldige import-token.")
                if config.allowed_users and login.casefold() not in config.allowed_users:
                    raise ApiError(403, "Deze Tailscale-gebruiker heeft geen toegang tot de adressenapp.")
                name = decode_identity(self.headers.get("Tailscale-User-Name")) or login
                return {"name": name[:150], "login": login, "authMode": "tailscale"}
            name = self.headers.get("X-User-Name", "Lokale gebruiker").strip() or "Lokale gebruiker"
            return {"name": name[:150], "login": "", "authMode": "none"}

        def handle_api(self, parsed):
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            if parts == ["api", "health"]:
                if self.command != "GET":
                    raise ApiError(405, "Methode niet toegestaan.")
                self.send_json(200, {"status": "ok"})
                return
            if parts == ["api", "session"] and self.command == "GET":
                actor = self.authenticate()
                self.send_json(200, {
                    "user": {"name": actor["name"], "login": actor["login"]},
                    "authMode": actor["authMode"],
                })
                return
            import_endpoint = parts == ["api", "import"] and self.command == "POST"
            actor = self.authenticate(import_endpoint=import_endpoint)
            if self.command in ("POST", "PUT", "DELETE"):
                self.check_origin()
            query = parse_qs(parsed.query)
            if parts == ["api", "push", "config"] and self.command == "GET":
                self.handle_push_config(query, actor)
                return
            if parts == ["api", "push", "subscription"]:
                self.handle_push_subscription(actor)
                return
            if parts == ["api", "push", "test"]:
                self.handle_push_test(actor)
                return
            if parts == ["api", "addresses"]:
                self.handle_addresses_collection(query, actor)
                return
            if len(parts) >= 3 and parts[:2] == ["api", "addresses"]:
                address_id = self.parse_id(parts[2])
                if len(parts) == 3:
                    self.handle_address_item(address_id, actor)
                    return
                if parts[3] == "christmas-cards" and len(parts) in (4, 5):
                    self.handle_christmas_card(address_id, parts, actor)
                    return
            if parts == ["api", "activities"] and self.command == "GET":
                try:
                    limit = int(query.get("limit", ["30"])[0])
                except ValueError as error:
                    raise ApiError(400, "Limit moet een getal zijn.") from error
                self.send_json(200, {
                    "activities": database.list_activities(limit),
                    "total": database.count_activities(),
                })
                return
            if parts == ["api", "export"] and self.command == "GET":
                self.handle_export(query)
                return
            if import_endpoint:
                self.handle_import(actor)
                return
            raise ApiError(404, "API-eindpunt niet gevonden.")

        def handle_push_config(self, query, actor):
            endpoint = query.get("endpoint", [""])[0]
            if len(endpoint) > 4096:
                raise ApiError(400, "Ongeldige push-endpoint.")
            subscription = None
            if endpoint:
                subscription = database.get_push_subscription(endpoint, push_owner(actor))
            self.send_json(200, {
                "publicKey": push_service.public_key,
                **push_service.status(subscription),
            })

        def handle_push_test(self, actor):
            if self.command != "POST":
                raise ApiError(405, "Methode niet toegestaan.")
            body = self.read_json()
            endpoint = body.get("endpoint") if isinstance(body, dict) else None
            if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 4096:
                raise ApiError(400, "Geef een geldige push-endpoint op.")
            owner = push_owner(actor)
            subscription = database.get_push_subscription(endpoint, owner)
            if subscription is None:
                raise ApiError(404, "Schakel eerst pushmeldingen in voor dit apparaat.")
            try:
                result = push_service.send_now(subscription)
            except WebPushException as error:
                if error.status_code in (404, 410):
                    database.delete_push_subscription(endpoint, owner)
                    raise ApiError(
                        410,
                        "Dit pushabonnement is verlopen. Zet pushmeldingen uit en weer aan.",
                    ) from error
                raise ApiError(
                    502, "De pushdienst heeft de testmelding niet geaccepteerd."
                ) from error
            except Exception as error:
                raise ApiError(
                    502, "De testmelding kon niet worden verstuurd. Probeer het opnieuw."
                ) from error
            self.send_json(200, result)

        def handle_push_subscription(self, actor):
            owner = push_owner(actor)
            if self.command == "PUT":
                body = self.read_json()
                if not isinstance(body, dict) or not isinstance(body.get("debug"), bool):
                    raise ApiError(400, "Geef een pushabonnement en debugstatus op.")
                try:
                    data = normalize_push_subscription(
                        body.get("subscription"), body.get("timeZone", "UTC")
                    )
                except ValueError as error:
                    raise ApiError(400, str(error)) from error
                subscription = database.save_push_subscription(
                    data, owner, actor["name"], body["debug"]
                )
                self.send_json(200, push_service.status(subscription))
                return
            if self.command == "DELETE":
                body = self.read_json()
                endpoint = body.get("endpoint") if isinstance(body, dict) else None
                if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 4096:
                    raise ApiError(400, "Geef een geldige push-endpoint op.")
                database.delete_push_subscription(endpoint, owner)
                self.send_json(200, {"enabled": False, "debugEnabled": False, "nextTestAt": None})
                return
            raise ApiError(405, "Methode niet toegestaan.")

        def parse_id(self, value):
            try:
                address_id = int(value)
            except ValueError as error:
                raise ApiError(404, "Adres niet gevonden.") from error
            if address_id < 1:
                raise ApiError(404, "Adres niet gevonden.")
            return address_id

        def handle_addresses_collection(self, query, actor):
            if self.command == "GET":
                raw_year = query.get("year", [""])[0].strip()
                year = parse_year(raw_year) if raw_year else None
                card_status = query.get("card_status", ["all"])[0]
                if card_status not in ("all", "with", "without"):
                    raise ApiError(400, "card_status moet all, with of without zijn.")
                search = query.get("search", [""])[0]
                self.send_json(200, {
                    "addresses": database.list_addresses(search=search, year=year, card_status=card_status)
                })
                return
            if self.command == "POST":
                data = normalize_address(self.read_json())
                self.send_json(201, {"address": database.create_address(data, actor["name"])})
                return
            raise ApiError(405, "Methode niet toegestaan.")

        def handle_address_item(self, address_id, actor):
            if self.command == "GET":
                self.send_json(200, {"address": database.get_address(address_id)})
                return
            if self.command == "PUT":
                data = normalize_address(self.read_json())
                self.send_json(200, {"address": database.update_address(address_id, data, actor["name"])})
                return
            if self.command == "DELETE":
                database.delete_address(address_id, actor["name"])
                self.send_json(200, {"deleted": address_id})
                return
            raise ApiError(405, "Methode niet toegestaan.")

        def handle_christmas_card(self, address_id, parts, actor):
            if len(parts) == 4 and self.command == "POST":
                body = self.read_json()
                if not isinstance(body, dict):
                    raise ApiError(400, "Geef een object met year mee.")
                year = parse_year(body.get("year"))
                address = database.set_christmas_year(address_id, year, True, actor["name"])
                self.send_json(200, {"address": address})
                return
            if len(parts) == 5 and self.command == "DELETE":
                year = parse_year(parts[4])
                address = database.set_christmas_year(address_id, year, False, actor["name"])
                self.send_json(200, {"address": address})
                return
            raise ApiError(405, "Methode niet toegestaan.")

        def handle_export(self, query):
            export_format = query.get("format", ["xlsx"])[0].lower()
            addresses = database.list_addresses()
            if export_format == "xlsx":
                body = addresses_to_xlsx(addresses)
                content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                filename = "adressen.xlsx"
            elif export_format in ("txt", "text"):
                body = addresses_to_text(addresses).encode("utf-8")
                content_type = "text/plain; charset=utf-8"
                filename = "adressen.txt"
            else:
                raise ApiError(400, "Exportformaat moet xlsx of txt zijn.")
            self.send_bytes(200, body, content_type, {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            })

        def handle_import(self, actor):
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            raw_body = self.read_body()
            if content_type == "application/json":
                try:
                    payload = json.loads(raw_body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ApiError(400, "Ongeldige JSON in de aanvraag.") from error
                if isinstance(payload, dict) and "text" in payload:
                    entries = parse_import_text(payload["text"])
                elif isinstance(payload, dict) and "addresses" in payload:
                    entries = payload["addresses"]
                elif isinstance(payload, list):
                    entries = payload
                elif isinstance(payload, dict):
                    entries = [payload]
                else:
                    raise ApiError(400, "De import bevat geen adressen.")
            elif content_type in ("text/plain", "text/csv", "text/tab-separated-values"):
                try:
                    entries = parse_import_text(raw_body.decode("utf-8"))
                except UnicodeDecodeError as error:
                    raise ApiError(400, "De import moet UTF-8 tekst zijn.") from error
            else:
                raise ApiError(415, "Gebruik JSON, text/plain of text/csv voor import.")
            if not isinstance(entries, list) or not entries:
                raise ApiError(400, "De import bevat geen adressen.")
            normalized = []
            for index, entry in enumerate(entries, start=1):
                try:
                    normalized.append(normalize_address(entry))
                except ValueError as error:
                    raise ApiError(400, f"Adres {index}: {error}") from error
            result = database.import_addresses(normalized, actor["name"])
            self.send_json(200, result)

        def serve_static(self, request_path):
            public_dir = config.public_dir.resolve()
            relative = "index.html" if request_path in ("", "/") else unquote(request_path).lstrip("/")
            candidate = (public_dir / relative).resolve()
            if not candidate.is_relative_to(public_dir) or not candidate.is_file():
                raise ApiError(404, "Bestand niet gevonden.")
            content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type in ("application/javascript", "application/manifest+json"):
                content_type += "; charset=utf-8"
            cache_control = "no-cache" if candidate.suffix in (".html", ".js", ".css", ".webmanifest") else "public, max-age=3600"
            headers = {"Cache-Control": cache_control}
            if candidate.name == "sw.js":
                headers["Service-Worker-Allowed"] = "/"
            self.send_bytes(200, candidate.read_bytes(), content_type, headers)

    return AppHandler


def create_server(config=None, database=None):
    config = config or Config.from_env()
    database = database or Database(config.database_path)
    push_service = PushService(config, database)
    server = ThreadingHTTPServer(
        (config.host, config.port), make_handler(config, database, push_service)
    )
    server.daemon_threads = True
    server.app_config = config
    server.app_database = database
    server.push_service = push_service
    return server
