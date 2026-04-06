#!/usr/bin/env python3
from __future__ import annotations

import base64
import datetime as dt
import email.message
import hmac
import hashlib
import json
import mimetypes
import os
import pathlib
import secrets
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
import smtplib
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

BASE_DIR = pathlib.Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "app.db"
COOKIE_NAME = "bem_auth"
TOKYO = ZoneInfo("Asia/Tokyo")
DB_LOCK = threading.RLock()


def load_env_file(path: pathlib.Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_env_file(BASE_DIR / ".env")

CONFIG = {
    "port": int(os.getenv("PORT", "3000")),
    "timezone": os.getenv("TIMEZONE", "Asia/Tokyo"),
    "app_secret": os.getenv("APP_SECRET", secrets.token_urlsafe(32)),
    "admin_password": os.getenv("ADMIN_PASSWORD", "admin1234"),
    "tablet_password": os.getenv("TABLET_PASSWORD", "tablet1234"),
    "default_tablet_name": os.getenv("DEFAULT_TABLET_NAME", "受付タブレット"),
    "org_names": [
        item.strip()
        for item in os.getenv("ORG_NAMES", "A団体,B団体,C団体,D団体,E団体,F団体,G団体").split(",")
        if item.strip()
    ],
    "smtp_host": os.getenv("SMTP_HOST", "").strip(),
    "smtp_port": int(os.getenv("SMTP_PORT", "587")),
    "smtp_secure": os.getenv("SMTP_SECURE", "false").lower() == "true",
    "smtp_user": os.getenv("SMTP_USER", "").strip(),
    "smtp_pass": os.getenv("SMTP_PASS", "").strip(),
    "smtp_from": os.getenv("SMTP_FROM", "").strip(),
    "notify_emails": [x.strip() for x in os.getenv("NOTIFY_EMAILS", "").split(",") if x.strip()],
    "notify_webhook_url": os.getenv("NOTIFY_WEBHOOK_URL", "").strip(),
}


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def now_iso() -> str:
    return now_utc().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def tokyo_now() -> dt.datetime:
    return dt.datetime.now(TOKYO)


def tokyo_date_str(at: dt.datetime | None = None) -> str:
    current = at.astimezone(TOKYO) if at else tokyo_now()
    return current.strftime("%Y-%m-%d")


def parse_iso(value: str | None) -> str | None:
    return value or None


def sanitize_display_name(value: str | None, fallback: str) -> str:
    text = " ".join((value or "").strip().split())
    if not text:
        return fallback
    return text[:40]


def db_connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with DB_LOCK, db_connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS organizations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                current_status TEXT NOT NULL CHECK (current_status IN ('white', 'red')),
                updated_at TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                updated_by_type TEXT NOT NULL CHECK (updated_by_type IN ('tablet', 'admin', 'system'))
            );

            CREATE TABLE IF NOT EXISTS status_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                org_name TEXT NOT NULL,
                before_status TEXT NOT NULL CHECK (before_status IN ('white', 'red')),
                after_status TEXT NOT NULL CHECK (after_status IN ('white', 'red')),
                changed_at TEXT NOT NULL,
                changed_by TEXT NOT NULL,
                changed_by_type TEXT NOT NULL CHECK (changed_by_type IN ('tablet', 'admin', 'system')),
                note TEXT,
                source_ip TEXT,
                FOREIGN KEY (org_id) REFERENCES organizations(id)
            );

            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS notification_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_date TEXT NOT NULL,
                notification_type TEXT NOT NULL,
                payload_json TEXT,
                sent_at TEXT NOT NULL,
                channel TEXT NOT NULL,
                status TEXT NOT NULL,
                UNIQUE(notification_date, notification_type)
            );
            """
        )

        row = conn.execute("SELECT COUNT(*) AS count FROM organizations").fetchone()
        if row["count"] == 0:
            created_at = now_iso()
            conn.executemany(
                """
                INSERT INTO organizations (name, current_status, updated_at, updated_by, updated_by_type)
                VALUES (?, 'white', ?, 'system', 'system')
                """,
                [(name, created_at) for name in CONFIG["org_names"]],
            )
            set_state(conn, "all_red", "false")
            set_state(conn, "all_red_at", "")

        refresh_all_red_state(conn)
        conn.commit()


def get_state(conn: sqlite3.Connection, key: str, fallback: str = "") -> str:
    row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row and row["value"] is not None else fallback


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO app_state (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, value),
    )


def fetch_organizations(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT id, name, current_status, updated_at, updated_by, updated_by_type
        FROM organizations
        ORDER BY id ASC
        """
    ).fetchall()


def compute_all_red(organizations: list[sqlite3.Row]) -> bool:
    return len(organizations) > 0 and all(row["current_status"] == "red" for row in organizations)


def refresh_all_red_state(conn: sqlite3.Connection, changed_at: str | None = None) -> dict:
    organizations = fetch_organizations(conn)
    all_red = compute_all_red(organizations)
    prev_all_red = get_state(conn, "all_red", "false") == "true"
    set_state(conn, "all_red", "true" if all_red else "false")

    if all_red and not prev_all_red:
        set_state(conn, "all_red_at", changed_at or now_iso())
    elif not all_red:
        set_state(conn, "all_red_at", "")

    return {
        "allRed": all_red,
        "allRedAt": get_state(conn, "all_red_at", "") or None if all_red else None,
    }


def build_overview(conn: sqlite3.Connection) -> dict:
    organizations = [dict(row) for row in fetch_organizations(conn)]
    white_count = sum(1 for row in organizations if row["current_status"] == "white")
    red_count = len(organizations) - white_count
    all_red = white_count == 0 and len(organizations) > 0
    stored_all_red = get_state(conn, "all_red", "false") == "true"
    if all_red != stored_all_red:
        refresh_all_red_state(conn)
        conn.commit()

    return {
        "generatedAt": now_iso(),
        "organizations": organizations,
        "totals": {
            "total": len(organizations),
            "white": white_count,
            "red": red_count,
        },
        "allRed": all_red,
        "allRedAt": get_state(conn, "all_red_at", "") or None if all_red else None,
    }


def create_token(payload: dict) -> str:
    encoded_payload = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).rstrip(b"=")
    signature = hmac.new(CONFIG["app_secret"].encode("utf-8"), encoded_payload, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=")
    return f"{encoded_payload.decode('ascii')}.{encoded_signature.decode('ascii')}"


def decode_base64url(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def verify_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    payload_b64, signature_b64 = token.split(".", 1)
    expected = hmac.new(CONFIG["app_secret"].encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = decode_base64url(signature_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected, provided):
        return None
    try:
        payload = json.loads(decode_base64url(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if payload.get("exp", 0) < int(time.time()):
        return None
    if payload.get("role") not in {"tablet", "admin"}:
        return None
    return {
        "role": payload["role"],
        "displayName": payload.get("displayName", ""),
    }


def read_auth(handler: "AppHandler") -> dict | None:
    cookie_header = handler.headers.get("Cookie", "")
    cookie = SimpleCookie()
    cookie.load(cookie_header)
    morsel = cookie.get(COOKIE_NAME)
    if not morsel:
        return None
    return verify_token(morsel.value)


def make_cookie_header(token: str, max_age: int = 60 * 60 * 24 * 7) -> str:
    parts = [
        f"{COOKIE_NAME}={urllib.parse.quote(token)}",
        "Path=/",
        f"Max-Age={max_age}",
        "HttpOnly",
        "SameSite=Lax",
    ]
    return "; ".join(parts)


def clear_cookie_header() -> str:
    return f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"


def get_source_ip(handler: "AppHandler") -> str:
    forwarded = handler.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return handler.client_address[0]


def change_organization_status(
    *,
    org_id: int,
    next_status: str,
    note: str | None,
    changed_by: str,
    changed_by_type: str,
    source_ip: str,
) -> dict:
    if next_status not in {"white", "red"}:
        raise ValueError("status は white または red を指定してください。")

    with DB_LOCK, db_connect() as conn:
        org = conn.execute(
            """
            SELECT id, name, current_status, updated_at, updated_by, updated_by_type
            FROM organizations
            WHERE id = ?
            """,
            (org_id,),
        ).fetchone()
        if not org:
            raise LookupError("団体が見つかりません。")

        if org["current_status"] != next_status:
            timestamp = now_iso()
            conn.execute(
                """
                UPDATE organizations
                SET current_status = ?, updated_at = ?, updated_by = ?, updated_by_type = ?
                WHERE id = ?
                """,
                (next_status, timestamp, changed_by, changed_by_type, org_id),
            )
            conn.execute(
                """
                INSERT INTO status_logs (
                    org_id, org_name, before_status, after_status,
                    changed_at, changed_by, changed_by_type, note, source_ip
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    org["id"],
                    org["name"],
                    org["current_status"],
                    next_status,
                    timestamp,
                    changed_by,
                    changed_by_type,
                    note or None,
                    source_ip,
                ),
            )
            refresh_all_red_state(conn, changed_at=timestamp)
            conn.commit()
        return build_overview(conn)


def fetch_logs(limit: int = 100) -> list[dict]:
    with DB_LOCK, db_connect() as conn:
        rows = conn.execute(
            """
            SELECT id, org_id, org_name, before_status, after_status, changed_at, changed_by, changed_by_type, note, source_ip
            FROM status_logs
            ORDER BY datetime(changed_at) DESC, id DESC
            LIMIT ?
            """,
            (max(1, min(limit, 500)),),
        ).fetchall()
        return [dict(row) for row in rows]


def send_notifications(subject: str, body: str, payload: dict) -> list[dict]:
    results: list[dict] = []

    if CONFIG["smtp_host"] and CONFIG["smtp_from"] and CONFIG["notify_emails"]:
        try:
            msg = email.message.EmailMessage()
            msg["Subject"] = subject
            msg["From"] = CONFIG["smtp_from"]
            msg["To"] = ", ".join(CONFIG["notify_emails"])
            msg.set_content(body)

            if CONFIG["smtp_secure"]:
                with smtplib.SMTP_SSL(CONFIG["smtp_host"], CONFIG["smtp_port"], timeout=20) as smtp:
                    if CONFIG["smtp_user"]:
                        smtp.login(CONFIG["smtp_user"], CONFIG["smtp_pass"])
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(CONFIG["smtp_host"], CONFIG["smtp_port"], timeout=20) as smtp:
                    smtp.ehlo()
                    try:
                        smtp.starttls()
                        smtp.ehlo()
                    except Exception:
                        pass
                    if CONFIG["smtp_user"]:
                        smtp.login(CONFIG["smtp_user"], CONFIG["smtp_pass"])
                    smtp.send_message(msg)
            results.append({"channel": "email", "success": True})
        except Exception as exc:  # noqa: BLE001
            results.append({"channel": "email", "success": False, "error": str(exc)})

    if CONFIG["notify_webhook_url"]:
        try:
            request = urllib.request.Request(
                CONFIG["notify_webhook_url"],
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status >= 400:
                    raise RuntimeError(f"Webhook returned {response.status}")
            results.append({"channel": "webhook", "success": True})
        except Exception as exc:  # noqa: BLE001
            results.append({"channel": "webhook", "success": False, "error": str(exc)})

    if not results:
        results.append({"channel": "none", "success": False, "error": "通知先が未設定です。"})

    return results


def run_22_notification(force: bool = False) -> dict:
    notification_type = "manual_test" if force else "22white"
    current_date = tokyo_date_str()

    with DB_LOCK, db_connect() as conn:
        if not force:
            existing = conn.execute(
                "SELECT id FROM notification_runs WHERE notification_date = ? AND notification_type = ?",
                (current_date, notification_type),
            ).fetchone()
            if existing:
                return {"skipped": True, "reason": "already_sent"}

        white_orgs = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM organizations WHERE current_status = 'white' ORDER BY id ASC"
            ).fetchall()
        ]
        if len(white_orgs) == 0 and not force:
            return {"skipped": True, "reason": "no_white_tags"}

        overview = build_overview(conn)

    subject = (
        f"【テスト通知】退室管理システム {current_date}"
        if force
        else f"【22時確認】白札が残っています（{current_date}）"
    )
    body = (
        f"{current_date} の退室管理システム通知テストです。\n\n"
        f"現在の白札: {'、'.join(white_orgs) if white_orgs else 'なし'}"
        if force
        else f"{current_date} 22:00 時点で白札の団体があります。\n\n"
        f"対象団体: {'、'.join(white_orgs)}\n"
        f"赤: {overview['totals']['red']} / 白: {overview['totals']['white']}"
    )
    payload = {
        "event": "manual_test" if force else "white_remaining_at_22",
        "date": current_date,
        "whiteOrganizations": white_orgs,
        "totals": overview["totals"],
        "allRed": overview["allRed"],
        "allRedAt": overview["allRedAt"],
        "text": body,
    }
    results = send_notifications(subject, body, payload)
    status = (
        "sent"
        if any(item["success"] for item in results)
        else "no_channel"
        if results and results[0]["channel"] == "none"
        else "failed"
    )
    channel_summary = ",".join(f"{item['channel']}:{'ok' if item['success'] else 'ng'}" for item in results)

    with DB_LOCK, db_connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO notification_runs (
                notification_date, notification_type, payload_json, sent_at, channel, status
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (current_date, notification_type, json.dumps({"payload": payload, "results": results}, ensure_ascii=False), now_iso(), channel_summary, status),
        )
        conn.commit()

    return {
        "skipped": False,
        "status": status,
        "channelResults": results,
        "payload": payload,
    }


def notification_scheduler(stop_event: threading.Event) -> None:
    last_minute_key = None
    while not stop_event.is_set():
        now = tokyo_now()
        minute_key = now.strftime("%Y-%m-%d %H:%M")
        if minute_key != last_minute_key:
            last_minute_key = minute_key
            if now.hour == 22 and now.minute == 0:
                try:
                    result = run_22_notification(force=False)
                    print("[22:00 notification]", json.dumps(result, ensure_ascii=False))
                except Exception as exc:  # noqa: BLE001
                    print("[22:00 notification] failed", exc)
        stop_event.wait(5)


class AppHandler(BaseHTTPRequestHandler):
    server_version = "BuildingExitManager/1.0"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            return self.send_json(HTTPStatus.OK, {"ok": True, "generatedAt": now_iso(), "timezone": CONFIG["timezone"]})
        if path == "/api/me":
            auth = read_auth(self)
            return self.send_json(HTTPStatus.OK, {"authenticated": auth is not None, "auth": auth})
        if path == "/api/statuses":
            auth = self.require_auth({"tablet", "admin"})
            if auth is None:
                return
            with DB_LOCK, db_connect() as conn:
                overview = build_overview(conn)
            return self.send_json(HTTPStatus.OK, overview)
        if path == "/api/logs":
            auth = self.require_auth({"admin"})
            if auth is None:
                return
            params = urllib.parse.parse_qs(parsed.query)
            try:
                limit = int(params.get("limit", ["100"])[0])
            except ValueError:
                limit = 100
            return self.send_json(HTTPStatus.OK, {"items": fetch_logs(limit)})

        if path in {"/", "/login"}:
            return self.serve_file(PUBLIC_DIR / "login.html")
        if path == "/reception":
            return self.serve_file(PUBLIC_DIR / "reception.html")
        if path == "/admin":
            return self.serve_file(PUBLIC_DIR / "admin.html")

        static_path = self.safe_public_path(path)
        if static_path and static_path.exists() and static_path.is_file():
            return self.serve_file(static_path)

        return self.redirect("/")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self.read_json_body()

        if path == "/api/login":
            return self.handle_login(body)
        if path == "/api/logout":
            return self.handle_logout()
        if path == "/api/admin/notifications/test":
            auth = self.require_auth({"admin"})
            if auth is None:
                return
            try:
                result = run_22_notification(force=True)
                return self.send_json(HTTPStatus.OK, result)
            except Exception as exc:  # noqa: BLE001
                return self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        if path.startswith("/api/organizations/") and path.endswith("/toggle"):
            auth = self.require_auth({"tablet", "admin"})
            if auth is None:
                return
            try:
                org_id = int(path.split("/")[3])
            except Exception:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "団体IDが不正です。"})
            with DB_LOCK, db_connect() as conn:
                org = conn.execute(
                    "SELECT id, current_status FROM organizations WHERE id = ?",
                    (org_id,),
                ).fetchone()
            if not org:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "団体が見つかりません。"})
            next_status = "red" if org["current_status"] == "white" else "white"
            try:
                overview = change_organization_status(
                    org_id=org_id,
                    next_status=next_status,
                    note=(body or {}).get("note"),
                    changed_by=sanitize_display_name(
                        auth.get("displayName"),
                        "管理者" if auth.get("role") == "admin" else CONFIG["default_tablet_name"],
                    ),
                    changed_by_type=auth["role"],
                    source_ip=get_source_ip(self),
                )
                return self.send_json(HTTPStatus.OK, overview)
            except LookupError as exc:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        if path.startswith("/api/organizations/") and path.endswith("/set"):
            auth = self.require_auth({"admin"})
            if auth is None:
                return
            try:
                org_id = int(path.split("/")[3])
            except Exception:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "団体IDが不正です。"})
            try:
                overview = change_organization_status(
                    org_id=org_id,
                    next_status=str((body or {}).get("status", "")),
                    note=(body or {}).get("note"),
                    changed_by=sanitize_display_name(auth.get("displayName"), "管理者"),
                    changed_by_type="admin",
                    source_ip=get_source_ip(self),
                )
                return self.send_json(HTTPStatus.OK, overview)
            except LookupError as exc:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        return self.send_json(HTTPStatus.NOT_FOUND, {"error": "API が見つかりません。"})

    def handle_login(self, body: dict | None) -> None:
        payload = body or {}
        role = str(payload.get("role", ""))
        password = str(payload.get("password", ""))
        display_name = sanitize_display_name(
            payload.get("displayName"),
            "管理者" if role == "admin" else CONFIG["default_tablet_name"],
        )

        if role == "admin":
            if password != CONFIG["admin_password"]:
                return self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "管理者パスワードが違います。"})
        elif role == "tablet":
            if password != CONFIG["tablet_password"]:
                return self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "受付端末パスワードが違います。"})
        else:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "role は admin または tablet を指定してください。"})

        token = create_token({
            "role": role,
            "displayName": display_name,
            "exp": int(time.time()) + 60 * 60 * 24 * 7,
        })
        return self.send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "role": role,
                "displayName": display_name,
                "redirectTo": "/admin" if role == "admin" else "/reception",
            },
            extra_headers={"Set-Cookie": make_cookie_header(token)},
        )

    def handle_logout(self) -> None:
        return self.send_json(HTTPStatus.OK, {"ok": True}, extra_headers={"Set-Cookie": clear_cookie_header()})

    def read_json_body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return None

    def require_auth(self, allowed_roles: set[str]) -> dict | None:
        auth = read_auth(self)
        if auth is None:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "ログインが必要です。"})
            return None
        if auth.get("role") not in allowed_roles:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "この操作は許可されていません。"})
            return None
        return auth

    def send_json(self, status: HTTPStatus, payload: dict, extra_headers: dict | None = None) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(encoded)

    def serve_file(self, file_path: pathlib.Path) -> None:
        try:
            content = file_path.read_bytes()
        except FileNotFoundError:
            return self.redirect("/")
        mime_type, _ = mimetypes.guess_type(str(file_path))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime_type or 'application/octet-stream'}")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.end_headers()

    def safe_public_path(self, request_path: str) -> pathlib.Path | None:
        normalized = pathlib.Path(urllib.parse.unquote(request_path.lstrip("/")))
        candidate = (PUBLIC_DIR / normalized).resolve()
        try:
            candidate.relative_to(PUBLIC_DIR.resolve())
        except ValueError:
            return None
        return candidate

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        print("%s - - [%s] %s" % (self.address_string(), self.log_date_time_string(), format % args))


class AppServer(ThreadingHTTPServer):
    daemon_threads = True


def main() -> None:
    init_db()
    stop_event = threading.Event()
    scheduler = threading.Thread(target=notification_scheduler, args=(stop_event,), daemon=True)
    scheduler.start()

    server = AppServer(("0.0.0.0", CONFIG["port"]), AppHandler)
    print(f"Building exit manager listening on http://localhost:{CONFIG['port']}")
    print(f"Timezone: {CONFIG['timezone']}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
