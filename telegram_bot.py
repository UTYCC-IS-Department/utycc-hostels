#!/usr/bin/env python3
"""
Zero-dependency Telegram Bot & Mini App helper for UTYCC Hostels.
Supports both webhook handling (via server.py) and standalone long-polling.
"""

import argparse
import html
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "hostels.db"
DEFAULT_MINI_APP_URL = "https://utycc-hostel.run.place"


def load_dotenv(env_path: Path = BASE_DIR / ".env") -> None:
    """Load simple KEY=VALUE pairs from .env if not already in os.environ."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_dotenv()


def get_bot_token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def get_mini_app_url() -> str:
    return os.environ.get("TELEGRAM_MINI_APP_URL", DEFAULT_MINI_APP_URL).strip() or DEFAULT_MINI_APP_URL


def get_webhook_secret() -> str:
    return os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()


def tg_api(method: str, payload: dict | None = None, token: str | None = None, timeout: int = 35) -> dict:
    """Call Telegram Bot API using stdlib urllib."""
    bot_token = token or get_bot_token()
    if not bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set.")
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API {method} failed ({exc.code}): {body}") from exc


def mini_app_keyboard(mini_app_url: str | None = None) -> dict:
    """Inline keyboard with Mini App launcher and quick hostel filters."""
    app_url = mini_app_url or get_mini_app_url()
    return {
        "inline_keyboard": [
            [
                {
                    "text": "🏠 Open UTYCC Hostels Mini App",
                    "web_app": {"url": app_url},
                }
            ],
            [
                {"text": "👧 မိန်းကလေး (Girls)", "callback_data": "gender:Girls"},
                {"text": "👦 ယောက်ျားလေး (Boys)", "callback_data": "gender:Boys"},
            ],
            [
                {"text": "📍 သုံးတောင် (Thone Taung)", "callback_data": "area:Thone Taung"},
                {"text": "📍 ပြင်စာ (Pyin Sar)", "callback_data": "area:Pyin Sar"},
            ],
        ]
    }


def mini_app_only_keyboard(mini_app_url: str | None = None) -> dict:
    app_url = mini_app_url or get_mini_app_url()
    return {
        "inline_keyboard": [
            [
                {
                    "text": "🗺️ View All & Map in Mini App",
                    "web_app": {"url": app_url},
                }
            ]
        ]
    }


def query_hostels(
    gender: str | None = None,
    query: str | None = None,
    limit: int = 10,
) -> tuple[list[dict], int]:
    """Query hostels from SQLite database. Returns (rows, total_matching)."""
    if not DB_PATH.exists():
        return [], 0
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        clauses = []
        params: list[str | int] = []
        if gender in ("Girls", "Boys"):
            clauses.append("gender = ?")
            params.append(gender)
        if query:
            like = f"%{query.strip()}%"
            clauses.append("(name LIKE ? OR name_my LIKE ? OR location LIKE ? OR phone LIKE ?)")
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        total = conn.execute(f"SELECT COUNT(*) FROM hostels {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT id, name, name_my, gender, price_display, price_min_mmk, location, phone
            FROM hostels
            {where_sql}
            ORDER BY price_min_mmk ASC, name ASC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [dict(r) for r in rows], int(total)
    finally:
        conn.close()


def format_hostel_list(rows: list[dict], total: int, title: str) -> str:
    """Format hostel list as Telegram HTML message."""
    if not rows:
        return (
            f"<b>{html.escape(title)}</b>\n\n"
            "မတွေ့ရှိပါ။ အခြားစကားလုံးဖြင့် ရှာကြည့်ပါ သို့မဟုတ် Mini App တွင် ကြည့်ပါ။\n"
            "<i>No matching hostels found. Try another keyword or open the Mini App.</i>"
        )

    lines = [f"<b>{html.escape(title)}</b> ({len(rows)}/{total})\n"]
    for idx, h in enumerate(rows, start=1):
        name = h.get("name_my") or h.get("name") or "Hostel"
        en_name = h.get("name") or ""
        display_name = f"{name} ({en_name})" if en_name and en_name != name else name
        badge = "👧" if h.get("gender") == "Girls" else "👦"
        price = h.get("price_display") or (
            f"{h['price_min_mmk']:,} MMK" if h.get("price_min_mmk") else "Contact"
        )
        loc = h.get("location") or "-"
        phone = h.get("phone") or "-"

        lines.append(
            f"{idx}. {badge} <b>{html.escape(display_name)}</b>\n"
            f"   💰 {html.escape(str(price))}  •  📍 {html.escape(str(loc))}\n"
            f"   📞 <code>{html.escape(str(phone))}</code>"
        )

    if total > len(rows):
        lines.append(f"\n<i>...and {total - len(rows)} more in the Mini App.</i>")
    return "\n".join(lines)


def send_message(chat_id: int, text: str, reply_markup: dict | None = None, token: str | None = None) -> None:
    payload: dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    tg_api("sendMessage", payload, token=token)


def handle_message(message: dict, token: str | None = None) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return

    text = (message.get("text") or "").strip()
    if not text:
        return

    cmd_parts = text.split(maxsplit=1)
    cmd = cmd_parts[0].lower().split("@")[0]
    arg = cmd_parts[1].strip() if len(cmd_parts) > 1 else ""

    if cmd in ("/start", "/app"):
        welcome = (
            "🏫 <b>UTYCC Hostels (UTYCC အဆောင်များ)</b>\n\n"
            "ပြင်ဦးလွင် UTYCC ကျောင်းအနီး အဆောင်များကို ဖုန်းနံပါတ်၊ ဈေးနှုန်း၊ မြေပုံများနှင့်တကွ အလွယ်တကူ ရှာဖွေနိုင်ပါပြီ။\n\n"
            "👇 အောက်ပါ <b>Mini App</b> ခလုတ်ကို နှိပ်ပြီး အဆောင်စာရင်းနှင့် မြေပုံကို ကြည့်ရှုပါ။\n"
            "<i>Tap the button below to open the interactive hostel directory & map, or type a hostel name / area to search.</i>"
        )
        send_message(chat_id, welcome, reply_markup=mini_app_keyboard(), token=token)
        return

    if cmd == "/girls":
        rows, total = query_hostels(gender="Girls", limit=10)
        send_message(
            chat_id,
            format_hostel_list(rows, total, "👧 မိန်းကလေးအဆောင်များ (Girls Hostels)"),
            reply_markup=mini_app_only_keyboard(),
            token=token,
        )
        return

    if cmd == "/boys":
        rows, total = query_hostels(gender="Boys", limit=10)
        send_message(
            chat_id,
            format_hostel_list(rows, total, "👦 ယောက်ျားလေးအဆောင်များ (Boys Hostels)"),
            reply_markup=mini_app_only_keyboard(),
            token=token,
        )
        return

    if cmd == "/help":
        help_text = (
            "ℹ️ <b>UTYCC Hostels Bot Commands</b>\n\n"
            "• /start or /app — Open Mini App\n"
            "• /girls — List Girls' Hostels\n"
            "• /boys — List Boys' Hostels\n"
            "• /search &lt;keyword&gt; — Search by name, area, or phone\n\n"
            "💡 You can also just send any keyword (e.g. <code>Thone Taung</code> or <code>09</code>) directly in this chat."
        )
        send_message(chat_id, help_text, reply_markup=mini_app_keyboard(), token=token)
        return

    if cmd == "/search":
        if not arg:
            send_message(
                chat_id,
                "🔍 ရှာလိုသော အဆောင်အမည် သို့မဟုတ် နေရာကို ထည့်ရေးပါ။\nExample: <code>/search Thone Taung</code>",
                token=token,
            )
            return
        rows, total = query_hostels(query=arg, limit=10)
        send_message(
            chat_id,
            format_hostel_list(rows, total, f"🔍 Search: {arg}"),
            reply_markup=mini_app_only_keyboard(),
            token=token,
        )
        return

    # Plain text in private chat acts as quick search
    if chat.get("type") == "private" and not text.startswith("/"):
        rows, total = query_hostels(query=text, limit=10)
        send_message(
            chat_id,
            format_hostel_list(rows, total, f"🔍 Results for: {text}"),
            reply_markup=mini_app_only_keyboard(),
            token=token,
        )


def handle_callback_query(callback: dict, token: str | None = None) -> None:
    cb_id = callback.get("id")
    data = callback.get("data", "")
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")

    if cb_id:
        try:
            tg_api("answerCallbackQuery", {"callback_query_id": cb_id}, token=token)
        except Exception:
            pass

    if not chat_id or ":" not in data:
        return

    kind, value = data.split(":", 1)
    if kind == "gender" and value in ("Girls", "Boys"):
        rows, total = query_hostels(gender=value, limit=10)
        title = "👧 မိန်းကလေးအဆောင်များ (Girls Hostels)" if value == "Girls" else "👦 ယောက်ျားလေးအဆောင်များ (Boys Hostels)"
        send_message(chat_id, format_hostel_list(rows, total, title), reply_markup=mini_app_only_keyboard(), token=token)
    elif kind == "area":
        rows, total = query_hostels(query=value, limit=10)
        send_message(chat_id, format_hostel_list(rows, total, f"📍 {value} Hostels"), reply_markup=mini_app_only_keyboard(), token=token)


def handle_update(update: dict, token: str | None = None) -> None:
    """Process a single Telegram Update object (safe for webhook or polling)."""
    if not isinstance(update, dict):
        return
    if "message" in update:
        handle_message(update["message"], token=token)
    elif "callback_query" in update:
        handle_callback_query(update["callback_query"], token=token)


def setup_bot(mini_app_url: str | None = None, token: str | None = None) -> None:
    """Configure bot menu button (Mini App), commands, and descriptions."""
    app_url = mini_app_url or get_mini_app_url()
    tg_api(
        "setChatMenuButton",
        {
            "menu_button": {
                "type": "web_app",
                "text": "🏠 Hostels",
                "web_app": {"url": app_url},
            }
        },
        token=token,
    )
    tg_api(
        "setMyCommands",
        {
            "commands": [
                {"command": "start", "description": "Open UTYCC Hostels Mini App"},
                {"command": "app", "description": "Launch Hostel Directory & Map"},
                {"command": "girls", "description": "List Girls' Hostels"},
                {"command": "boys", "description": "List Boys' Hostels"},
                {"command": "search", "description": "Search hostels by name or area"},
                {"command": "help", "description": "Show bot usage guide"},
            ]
        },
        token=token,
    )
    tg_api(
        "setMyShortDescription",
        {
            "short_description": "Student hostel directory & map near UTYCC (Pyin Oo Lwin). Open the Mini App to browse!"
        },
        token=token,
    )
    tg_api(
        "setMyDescription",
        {
            "description": (
                "UTYCC Hostels (UTYCC အဆောင်များ)\n\n"
                "Find student hostels near UTYCC (University of Technology, Yatanarpon Cyber City — Pyin Oo Lwin) "
                "with phone numbers, prices, locations, and interactive map."
            )
        },
        token=token,
    )
    print(f"Configured Telegram bot menu button -> {app_url}")


def run_polling() -> None:
    """Run long-polling loop (for local dev or standalone worker without webhook)."""
    token = get_bot_token()
    if not token:
        print("Error: TELEGRAM_BOT_TOKEN is not set.", file=sys.stderr)
        sys.exit(1)

    me = tg_api("getMe", token=token).get("result", {})
    print(f"Polling started for @{me.get('username')} (Mini App: {get_mini_app_url()})")
    offset = 0
    while True:
        try:
            resp = tg_api(
                "getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": ["message", "callback_query"]},
                token=token,
                timeout=35,
            )
            for upd in resp.get("result", []):
                offset = max(offset, upd["update_id"] + 1)
                try:
                    handle_update(upd, token=token)
                except Exception as exc:
                    print(f"[Bot] Error handling update {upd.get('update_id')}: {exc}", file=sys.stderr)
        except KeyboardInterrupt:
            print("\nBot polling stopped.")
            break
        except Exception as exc:
            print(f"[Bot] Polling error: {exc}", file=sys.stderr)
            time.sleep(3)


def main() -> None:
    parser = argparse.ArgumentParser(description="UTYCC Hostels Telegram Bot")
    parser.add_argument("--setup", action="store_true", help="Configure menu button, commands, and descriptions")
    parser.add_argument("--set-webhook", metavar="URL", nargs="?", const="", help="Set Telegram webhook URL")
    parser.add_argument("--delete-webhook", action="store_true", help="Remove Telegram webhook")
    args = parser.parse_args()

    if args.setup:
        setup_bot()
    elif args.set_webhook is not None:
        webhook_url = args.set_webhook.strip() or f"{get_mini_app_url().rstrip('/')}/api/telegram/webhook"
        payload: dict = {"url": webhook_url, "allowed_updates": ["message", "callback_query"]}
        secret = get_webhook_secret()
        if secret:
            payload["secret_token"] = secret
        res = tg_api("setWebhook", payload)
        print(f"Webhook set to {webhook_url}: {res}")
    elif args.delete_webhook:
        res = tg_api("deleteWebhook", {"drop_pending_updates": False})
        print(f"Webhook deleted: {res}")
    else:
        run_polling()


if __name__ == "__main__":
    main()
