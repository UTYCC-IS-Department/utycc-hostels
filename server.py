#!/usr/bin/env python3
"""
Lightweight zero-dependency HTTP server + SQLite backend for UTYCC Hostels.
Supports multi-senior concurrent delta publishing, change history, and JSON export.
"""

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import sqlite3
import sys
import threading
import urllib.parse
import urllib.request

import telegram_bot
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

mimetypes.add_type("application/manifest+json", ".webmanifest")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "hostels.db"
SEED_PATH = BASE_DIR / "hostels.json"
UPLOADS_DIR = BASE_DIR / "uploads"
CLOUDINARY_CLOUD_NAME = os.environ.get("CLOUDINARY_CLOUD_NAME", "dh6jges3r")
CLOUDINARY_API_KEY = os.environ.get("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.environ.get("CLOUDINARY_API_SECRET", "")
CLOUDINARY_UPLOAD_PRESET = os.environ.get("CLOUDINARY_UPLOAD_PRESET", "")

ALLOWED_STATIC_EXTS = {
    ".html", ".css", ".js", ".json", ".webmanifest", ".svg", ".png",
    ".jpg", ".jpeg", ".webp", ".ico", ".woff2", ".txt",
}

ALLOWED_MAP_HOSTS = {
    "maps.app.goo.gl",
    "goo.gl",
    "maps.google.com",
    "google.com",
    "www.google.com",
}

PHONE_RE = re.compile(r"(09[\d\-\s]{7,13})")

MYANMAR_NAMES = {
    "May Htet Zaw": "မေထက်ဇော်",
    "MiBa Yate": "မိဘရိပ်",
    "Aung Myin Thu": "အောင်မြင်သူ",
    "Myat Mon Kyaw": "မြတ်မွန်ကျော်",
    "Ngwe Chan Thar": "ငွေချမ်းသာ",
    "Ngwe Thaw Tar": "ငွေသော်တာ",
    "Si Thu": "စည်သူ",
    "Thi Ha Ba La": "သီဟဗလ",
    "Htoo Taw Win": "ထူးတော်ဝင်",
    "Shwe Pyae Aein": "ရွှေပြည်အိမ်",
    "Mine Myy": "မိုင်းမိုင်",
    "Ngwe La Yaung": "ငွေလရောင်",
    "Ngwe San Eain": "ငွေစံအိမ်",
    "Pa Nyar Thu Kha": "ပညာသုခ",
    "Taung Za Lat": "တောင်ဇလပ်",
    "Myaing ThaZin": "မြိုင်သဇင်",
    "Htet Nyi Naung": "ထက်ညီနောင်",
    "Inn Gyin San": "အင်ကြင်းစံ",
    "Lin Eain Thit": "လင်းအိမ်သစ်",
    "A Lin Thit": "အလင်းသစ်",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "hostel"


def extract_phone(notes) -> str:
    if not isinstance(notes, list):
        return ""
    for note in notes:
        m = PHONE_RE.search(str(note))
        if m:
            return re.sub(r"[\s\-]", "", m.group(1))
    return ""


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def row_to_dict(row: sqlite3.Row) -> dict:
    def loads_list(val):
        if not val:
            return []
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    return {
        "id": row["id"],
        "name": row["name"],
        "name_my": row["name_my"] if "name_my" in row.keys() and row["name_my"] else "",
        "gender": row["gender"],
        "price_display": row["price_display"] or "",
        "price_min_mmk": row["price_min_mmk"] or 0,
        "rooms_left": row["rooms_left"] if "rooms_left" in row.keys() else None,
        "location": row["location"] or "",
        "phone": row["phone"] or "",
        "detail_url": row["detail_url"] or "",
        "thumbnail_url": row["thumbnail_url"] or "",
        "header_image_url": row["header_image_url"] or "",
        "services": loads_list(row["services_json"]),
        "rules": loads_list(row["rules_json"]),
        "room_types_and_prices": loads_list(row["room_types_json"]),
        "notes": loads_list(row["notes_json"]),
        "benefits": loads_list(row["benefits_json"]),
        "gallery_images": loads_list(row["gallery_json"]),
        "map_embed_url": row["map_embed_url"] or "",
        "coordinates": {
            "lat": row["lat"] if row["lat"] is not None else 21.8835,
            "lng": row["lng"] if row["lng"] is not None else 96.3600,
        },
        "version": row["version"] or 1,
        "updated_at": row["updated_at"] or "",
        "updated_by": row["updated_by"] or "",
    }


def make_unique_id(conn: sqlite3.Connection, name: str, gender: str, preferred_id: str = "") -> str:
    base = slugify(preferred_id) if preferred_id else f"{slugify(name)}-{slugify(gender)}"
    candidate = base
    idx = 2
    while conn.execute("SELECT 1 FROM hostels WHERE id = ?", (candidate,)).fetchone():
        candidate = f"{base}-{idx}"
        idx += 1
    return candidate


def init_db() -> None:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS hostels (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_my TEXT DEFAULT '',
                gender TEXT NOT NULL,
                price_display TEXT,
                price_min_mmk INTEGER DEFAULT 0,
                rooms_left INTEGER DEFAULT NULL,
                location TEXT,
                phone TEXT,
                detail_url TEXT,
                thumbnail_url TEXT,
                header_image_url TEXT,
                services_json TEXT,
                rules_json TEXT,
                room_types_json TEXT,
                notes_json TEXT,
                benefits_json TEXT,
                gallery_json TEXT,
                map_embed_url TEXT,
                lat REAL,
                lng REAL,
                version INTEGER DEFAULT 1,
                updated_at TEXT,
                updated_by TEXT
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS change_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hostel_id TEXT,
                hostel_name TEXT,
                action TEXT NOT NULL,
                summary TEXT,
                editor_name TEXT,
                created_at TEXT NOT NULL
            );
        """)

        # Ensure name_my column exists and update Burmese hostel names directly in DB (keep English names like Lady Home)
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(hostels)").fetchall()]
        if "name_my" not in cols:
            conn.execute("ALTER TABLE hostels ADD COLUMN name_my TEXT DEFAULT '';")
        if "rooms_left" not in cols:
            conn.execute("ALTER TABLE hostels ADD COLUMN rooms_left INTEGER DEFAULT NULL;")
        for en_name, my_name in MYANMAR_NAMES.items():
            conn.execute(
                "UPDATE hostels SET name = ?, name_my = ? WHERE name = ?",
                (my_name, my_name, en_name),
            )
        conn.execute(
            "UPDATE hostels SET name = 'Lady Home', name_my = '' WHERE name = 'လေဒီဟုမ်း'"
        )

        count = conn.execute("SELECT COUNT(*) FROM hostels").fetchone()[0]
        if count == 0 and SEED_PATH.exists():
            with open(SEED_PATH, "r", encoding="utf-8") as f:
                seed_data = json.load(f)
            if isinstance(seed_data, list):
                now = utc_now_iso()
                conn.execute("BEGIN IMMEDIATE;")
                for item in seed_data:
                    if not isinstance(item, dict) or not item.get("name"):
                        continue
                    raw_name = str(item.get("name", "")).strip()
                    name = MYANMAR_NAMES.get(raw_name, raw_name)
                    name_my = name if raw_name in MYANMAR_NAMES else str(item.get("name_my", "")).strip()
                    gender = str(item.get("gender", "Girls")).strip() or "Girls"
                    hid = make_unique_id(conn, name, gender, str(item.get("id", "")))
                    coords = item.get("coordinates") or {}
                    lat = float(coords.get("lat", 21.8835))
                    lng = float(coords.get("lng", 96.3600))
                    notes = item.get("notes") or []
                    phone = str(item.get("phone", "")).strip() or extract_phone(notes)
                    price_min = int(item.get("price_min_mmk") or 0)
                    price_disp = str(item.get("price_display") or (f"{price_min}~MMK" if price_min else ""))

                    conn.execute(
                        """
                        INSERT INTO hostels (
                            id, name, name_my, gender, price_display, price_min_mmk, location, phone,
                            detail_url, thumbnail_url, header_image_url,
                            services_json, rules_json, room_types_json, notes_json,
                            benefits_json, gallery_json, map_embed_url, lat, lng,
                            version, updated_at, updated_by
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                        """,
                        (
                            hid, name, name_my, gender, price_disp, price_min,
                            str(item.get("location", "")).strip(),
                            phone,
                            str(item.get("detail_url", "")).strip(),
                            str(item.get("thumbnail_url", "")).strip(),
                            str(item.get("header_image_url", "")).strip(),
                            json.dumps(item.get("services") or [], ensure_ascii=False),
                            json.dumps(item.get("rules") or [], ensure_ascii=False),
                            json.dumps(item.get("room_types_and_prices") or [], ensure_ascii=False),
                            json.dumps(notes, ensure_ascii=False),
                            json.dumps(item.get("benefits") or [], ensure_ascii=False),
                            json.dumps(item.get("gallery_images") or [], ensure_ascii=False),
                            str(item.get("map_embed_url", "")).strip(),
                            lat, lng, now, "Initial Seed"
                        ),
                    )
                conn.commit()
                print(f"[DB] Seeded {len(seed_data)} hostels into {DB_PATH.name}")
    finally:
        conn.close()


def sanitize_hostel_payload(item: dict) -> dict:
    name_en = str(item.get("name", "")).strip()
    name_my = str(item.get("name_my", "")).strip()
    name = name_en or name_my
    if not name:
        raise ValueError("Hostel name is required")

    gender = str(item.get("gender", "Girls")).strip()
    if gender not in ("Girls", "Boys"):
        gender = "Girls"

    try:
        price_min = int(item.get("price_min_mmk") or 0)
        if price_min < 0:
            price_min = 0
    except (TypeError, ValueError):
        price_min = 0

    price_display = str(item.get("price_display") or "").strip()
    if not price_display and price_min > 0:
        price_display = f"{price_min}~MMK"

    coords = item.get("coordinates") or {}
    try:
        lat = float(coords.get("lat", item.get("lat", 21.8835)))
        lng = float(coords.get("lng", item.get("lng", 96.3600)))
    except (TypeError, ValueError):
        lat, lng = 21.8835, 96.3600

    def clean_list(val):
        if not isinstance(val, list):
            return []
        return [str(x).strip() for x in val if str(x).strip()]

    notes = clean_list(item.get("notes"))
    phone = str(item.get("phone", "")).strip() or extract_phone(notes)

    benefits = item.get("benefits")
    if not isinstance(benefits, list):
        benefits = []

    raw_rooms_left = item.get("rooms_left")
    if raw_rooms_left is None or str(raw_rooms_left).strip() == "":
        rooms_left = None
    else:
        try:
            rooms_left = max(0, min(999, int(raw_rooms_left)))
        except (TypeError, ValueError):
            rooms_left = None

    return {
        "name": name,
        "name_my": name_my,
        "gender": gender,
        "price_display": price_display,
        "price_min_mmk": price_min,
        "rooms_left": rooms_left,
        "location": str(item.get("location", "")).strip(),
        "phone": phone,
        "detail_url": str(item.get("detail_url", "")).strip(),
        "thumbnail_url": str(item.get("thumbnail_url", "")).strip(),
        "header_image_url": str(item.get("header_image_url", "")).strip(),
        "services": clean_list(item.get("services")),
        "rules": clean_list(item.get("rules")),
        "room_types_and_prices": clean_list(item.get("room_types_and_prices")),
        "notes": notes,
        "benefits": benefits,
        "gallery_images": clean_list(item.get("gallery_images"))[:7],
        "map_embed_url": str(item.get("map_embed_url", "")).strip(),
        "lat": lat,
        "lng": lng,
    }


def summarize_diff(old: dict, new: dict) -> str:
    changed = []
    if old["name"] != new["name"]:
        changed.append(f"Name: {old['name']} -> {new['name']}")
    if old["gender"] != new["gender"]:
        changed.append(f"Gender: {old['gender']} -> {new['gender']}")
    if old["price_min_mmk"] != new["price_min_mmk"]:
        changed.append(f"Price: {old['price_min_mmk']} -> {new['price_min_mmk']} MMK")
    if old.get("rooms_left") != new.get("rooms_left"):
        changed.append(f"Rooms left: {old.get('rooms_left')} -> {new.get('rooms_left')}")
    if old["location"] != new["location"]:
        changed.append(f"Location: {new['location']}")
    if old["phone"] != new["phone"]:
        changed.append(f"Phone: {new['phone']}")
    if old["services"] != new["services"]:
        changed.append("Services updated")
    if old["room_types_and_prices"] != new["room_types_and_prices"]:
        changed.append("Rooms/prices updated")
    if old["rules"] != new["rules"]:
        changed.append("Rules updated")
    if old["notes"] != new["notes"]:
        changed.append("Notes updated")
    if abs(old["coordinates"]["lat"] - new["lat"]) > 1e-5 or abs(old["coordinates"]["lng"] - new["lng"]) > 1e-5:
        changed.append("Map pin updated")
    if old["gallery_images"] != new["gallery_images"] or old["thumbnail_url"] != new["thumbnail_url"]:
        changed.append("Photos updated")
    return ", ".join(changed) if changed else "Details updated"


def extract_coords_from_text(text):
    if not text:
        return None
    decoded = unquote(text)
    patterns = [
        (re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)"), "exact_pin"),
        (re.compile(r"[?&](?:q|ll|query)=(-?\d+\.\d+),(-?\d+\.\d+)"), "query_pin"),
        (re.compile(r"/place/(-?\d+\.\d+),(-?\d+\.\d+)"), "place_pin"),
        (re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)"), "viewport_center"),
        (re.compile(r"center=(-?\d+\.\d+)%2C(-?\d+\.\d+)", re.IGNORECASE), "og_center"),
    ]
    for regex, source in patterns:
        m = regex.search(decoded) or regex.search(text)
        if m:
            lat, lng = float(m.group(1)), float(m.group(2))
            if -90 <= lat <= 90 and -180 <= lng <= 180:
                return {"lat": lat, "lng": lng, "source": source}
    return None


def resolve_google_maps_url(raw_input):
    m_url = re.search(r"https?://[^\s<>\"']+", str(raw_input or ""))
    target = m_url.group(0) if m_url else str(raw_input or "").strip()

    m_direct = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$", target)
    if m_direct:
        return {"ok": True, "lat": float(m_direct.group(1)), "lng": float(m_direct.group(2)), "source": "direct_coords"}

    parsed = urlparse(target)
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in ALLOWED_MAP_HOSTS:
        raise ValueError("Only Google Maps links are allowed")

    inline = extract_coords_from_text(target)
    if inline and inline["source"] != "viewport_center":
        return {"ok": True, **inline, "resolved_url": target}

    req = urllib.request.Request(
        target,
        headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        final_url = resp.geturl() or target
        found = extract_coords_from_text(final_url)
        if not found:
            html_body = resp.read(256 * 1024).decode("utf-8", errors="replace")
            found = extract_coords_from_text(html_body)
    if not found and inline:
        found = inline
    if not found:
        raise ValueError("Could not find coordinates in Google Maps link")
    return {"ok": True, **found, "resolved_url": final_url}


def upload_to_cloudinary(data_url):
    endpoint = f"https://api.cloudinary.com/v1_1/{CLOUDINARY_CLOUD_NAME}/image/upload"
    fields = {"file": data_url, "folder": "utycc-hostels"}
    if CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET:
        ts = str(int(datetime.now(timezone.utc).timestamp()))
        params = f"folder=utycc-hostels&timestamp={ts}{CLOUDINARY_API_SECRET}"
        sig = hashlib.sha1(params.encode("utf-8")).hexdigest()
        fields.update({"api_key": CLOUDINARY_API_KEY, "timestamp": ts, "signature": sig})
    elif CLOUDINARY_UPLOAD_PRESET:
        fields["upload_preset"] = CLOUDINARY_UPLOAD_PRESET
    else:
        return None

    encoded = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(endpoint, data=encoded, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        return res.get("secure_url") or res.get("url")


class HostelHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def send_json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        clean_path = urlparse(self.path).path
        if clean_path.startswith("/uploads/"):
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        elif clean_path in ("/", "/index.html", "/sw.js") or clean_path.endswith((".html", ".js", ".css")):
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        super().end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/hostels":
            conn = get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM hostels ORDER BY gender DESC, price_min_mmk ASC, name ASC"
                ).fetchall()
                self.send_json(HTTPStatus.OK, {
                    "hostels": [row_to_dict(r) for r in rows],
                    "count": len(rows),
                })
            finally:
                conn.close()
            return

        if path == "/api/history":
            conn = get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM change_logs ORDER BY id DESC LIMIT 50"
                ).fetchall()
                history = [
                    {
                        "id": r["id"],
                        "hostel_id": r["hostel_id"],
                        "hostel_name": r["hostel_name"],
                        "action": r["action"],
                        "summary": r["summary"],
                        "editor_name": r["editor_name"],
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
                self.send_json(HTTPStatus.OK, {"history": history})
            finally:
                conn.close()
            return

        if path == "/api/resolve-map":
            qs = parse_qs(parsed.query)
            raw_url = (qs.get("url") or [""])[0]
            try:
                res = resolve_google_maps_url(raw_url)
                self.send_json(HTTPStatus.OK, res)
            except ValueError as ve:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(ve)})
            except Exception as exc:
                self.send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
            return

        if path == "/api/export":
            conn = get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM hostels ORDER BY gender DESC, price_min_mmk ASC, name ASC"
                ).fetchall()
                data = [row_to_dict(r) for r in rows]
                body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="hostels.json"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            finally:
                conn.close()
            return

        # Serve static files safely (block .db, .py, dotfiles)
        if path == "/":
            self.path = "/index.html"
            return super().do_GET()

        rel = path.lstrip("/")
        ext = Path(rel).suffix.lower()
        if rel.startswith(".") or ext not in ALLOWED_STATIC_EXTS:
            self.send_error(HTTPStatus.FORBIDDEN, "Access denied")
            return

        return super().do_GET()

    def handle_upload(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > 6 * 1024 * 1024:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Image too large (max 5MB)"})
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return

        data_url = str(payload.get("data_url", ""))
        m = re.match(r"^data:image/(webp|jpeg|jpg|png);base64,(.+)$", data_url, re.DOTALL)
        if not m:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Unsupported image format"})
            return

        fmt = m.group(1)
        ext = "jpg" if fmt in ("jpeg", "jpg") else fmt
        try:
            raw_bytes = base64.b64decode(m.group(2), validate=True)
        except Exception:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid base64 image"})
            return

        if len(raw_bytes) > 5 * 1024 * 1024:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Image exceeds 5MB"})
            return

        try:
            cloud_url = upload_to_cloudinary(data_url)
            if cloud_url:
                self.send_json(HTTPStatus.OK, {"ok": True, "url": cloud_url})
                return
        except Exception as exc:
            self.send_json(HTTPStatus.BAD_GATEWAY, {"error": f"Cloudinary upload failed: {exc}"})
            return

        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
        filename = f"{digest}.{ext}"
        dest = UPLOADS_DIR / filename
        if not dest.exists():
            tmp = UPLOADS_DIR / f".tmp_{filename}"
            tmp.write_bytes(raw_bytes)
            os.replace(tmp, dest)

        self.send_json(HTTPStatus.OK, {"ok": True, "url": f"/uploads/{filename}"})

    def handle_telegram_webhook(self):
        if not telegram_bot.get_bot_token():
            self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Telegram bot token not configured"})
            return

        expected_secret = telegram_bot.get_webhook_secret()
        if expected_secret:
            provided = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(provided, expected_secret):
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid webhook secret"})
                return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > 1024 * 1024:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid payload size"})
            return

        try:
            update = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return

        def _process():
            try:
                telegram_bot.handle_update(update)
            except Exception as exc:
                sys.stderr.write(f"[Telegram] Error handling update: {exc}\n")

        threading.Thread(target=_process, daemon=True).start()
        self.send_json(HTTPStatus.OK, {"ok": True})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            return self.handle_upload()
        if parsed.path == "/api/telegram/webhook":
            return self.handle_telegram_webhook()
        if parsed.path != "/api/hostels/publish":
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > 5 * 1024 * 1024:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid payload size"})
            return

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return

        editor_name = str(payload.get("editor_name") or "Senior").strip()[:60] or "Senior"
        changes = payload.get("changes") or {}
        added = changes.get("added") or []
        updated = changes.get("updated") or []
        deleted = changes.get("deleted") or []

        if not isinstance(added, list) or not isinstance(updated, list) or not isinstance(deleted, list):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid changes structure"})
            return

        now = utc_now_iso()
        applied = {"added": 0, "updated": 0, "deleted": 0}

        conn = get_conn()
        try:
            conn.execute("BEGIN IMMEDIATE;")

            for item in added:
                clean = sanitize_hostel_payload(item)
                hid = make_unique_id(conn, clean["name"], clean["gender"], str(item.get("id", "")))
                conn.execute(
                    """
                    INSERT INTO hostels (
                        id, name, name_my, gender, price_display, price_min_mmk, rooms_left, location, phone,
                        detail_url, thumbnail_url, header_image_url,
                        services_json, rules_json, room_types_json, notes_json,
                        benefits_json, gallery_json, map_embed_url, lat, lng,
                        version, updated_at, updated_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        hid, clean["name"], clean["name_my"], clean["gender"], clean["price_display"],
                        clean["price_min_mmk"], clean["rooms_left"], clean["location"], clean["phone"],
                        clean["detail_url"], clean["thumbnail_url"], clean["header_image_url"],
                        json.dumps(clean["services"], ensure_ascii=False),
                        json.dumps(clean["rules"], ensure_ascii=False),
                        json.dumps(clean["room_types_and_prices"], ensure_ascii=False),
                        json.dumps(clean["notes"], ensure_ascii=False),
                        json.dumps(clean["benefits"], ensure_ascii=False),
                        json.dumps(clean["gallery_images"], ensure_ascii=False),
                        clean["map_embed_url"], clean["lat"], clean["lng"],
                        now, editor_name,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO change_logs (hostel_id, hostel_name, action, summary, editor_name, created_at)
                    VALUES (?, ?, 'add', ?, ?, ?)
                    """,
                    (hid, clean["name"], f"Added ({clean['gender']}, {clean['price_min_mmk']} MMK)", editor_name, now),
                )
                applied["added"] += 1

            for item in updated:
                hid = str(item.get("id", "")).strip()
                if not hid:
                    continue
                existing_row = conn.execute("SELECT * FROM hostels WHERE id = ?", (hid,)).fetchone()
                if not existing_row:
                    continue
                old_dict = row_to_dict(existing_row)
                clean = sanitize_hostel_payload(item)
                summary = summarize_diff(old_dict, clean)

                conn.execute(
                    """
                    UPDATE hostels SET
                        name = ?, name_my = ?, gender = ?, price_display = ?, price_min_mmk = ?,
                        rooms_left = ?, location = ?, phone = ?, detail_url = ?, thumbnail_url = ?,
                        header_image_url = ?, services_json = ?, rules_json = ?,
                        room_types_json = ?, notes_json = ?, benefits_json = ?,
                        gallery_json = ?, map_embed_url = ?, lat = ?, lng = ?,
                        version = version + 1, updated_at = ?, updated_by = ?
                    WHERE id = ?
                    """,
                    (
                        clean["name"], clean["name_my"], clean["gender"], clean["price_display"],
                        clean["price_min_mmk"], clean["rooms_left"], clean["location"], clean["phone"],
                        clean["detail_url"], clean["thumbnail_url"], clean["header_image_url"],
                        json.dumps(clean["services"], ensure_ascii=False),
                        json.dumps(clean["rules"], ensure_ascii=False),
                        json.dumps(clean["room_types_and_prices"], ensure_ascii=False),
                        json.dumps(clean["notes"], ensure_ascii=False),
                        json.dumps(clean["benefits"], ensure_ascii=False),
                        json.dumps(clean["gallery_images"], ensure_ascii=False),
                        clean["map_embed_url"], clean["lat"], clean["lng"],
                        now, editor_name, hid,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO change_logs (hostel_id, hostel_name, action, summary, editor_name, created_at)
                    VALUES (?, ?, 'update', ?, ?, ?)
                    """,
                    (hid, clean["name"], summary, editor_name, now),
                )
                applied["updated"] += 1

            for del_item in deleted:
                hid = del_item.get("id") if isinstance(del_item, dict) else str(del_item)
                hid = str(hid or "").strip()
                if not hid:
                    continue
                existing_row = conn.execute("SELECT name FROM hostels WHERE id = ?", (hid,)).fetchone()
                if not existing_row:
                    continue
                conn.execute("DELETE FROM hostels WHERE id = ?", (hid,))
                conn.execute(
                    """
                    INSERT INTO change_logs (hostel_id, hostel_name, action, summary, editor_name, created_at)
                    VALUES (?, ?, 'delete', 'Removed from public directory', ?, ?)
                    """,
                    (hid, existing_row["name"], editor_name, now),
                )
                applied["deleted"] += 1

            conn.commit()
            rows = conn.execute(
                "SELECT * FROM hostels ORDER BY gender DESC, price_min_mmk ASC, name ASC"
            ).fetchall()
            self.send_json(HTTPStatus.OK, {
                "ok": True,
                "applied": applied,
                "hostels": [row_to_dict(r) for r in rows],
            })
        except ValueError as ve:
            conn.rollback()
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(ve)})
        except Exception as exc:
            conn.rollback()
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Database error: {exc}"})
        finally:
            conn.close()

    def log_message(self, format, *args):
        # Clean concise request logs
        sys.stderr.write(f"[HTTP] {self.address_string()} - {format % args}\n")


def main():
    port = int(os.environ.get("PORT", sys.argv[1] if len(sys.argv) > 1 else 8080))
    init_db()
    server = ThreadingHTTPServer(("0.0.0.0", port), HostelHandler)
    print(f"UTYCC Hostels server running at http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
