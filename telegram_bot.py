#!/usr/bin/env python3
"""
Zero-dependency Telegram Bot & Mini App launcher for UTYCC Hostels.
Supports both webhook handling (via server.py) and standalone long-polling.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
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
    """Inline keyboard with a single button to launch the Mini App."""
    app_url = mini_app_url or get_mini_app_url()
    return {
        "inline_keyboard": [
            [
                {
                    "text": "🏠 Open UTYCC Hostels",
                    "web_app": {"url": app_url},
                }
            ]
        ]
    }


def send_mini_app_prompt(chat_id: int, token: str | None = None) -> None:
    welcome = (
        "🏫 <b>UTYCC Hostels (UTYCC အဆောင်များ)</b>\n\n"
        "ပြင်ဦးလွင် UTYCC ကျောင်းအနီး အဆောင်များကို ကြည့်ရှုရန် အောက်ပါခလုတ်ကို နှိပ်ပါ။\n"
        "<i>Tap below to open the UTYCC Hostels Mini App.</i>"
    )
    tg_api(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": welcome,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": mini_app_keyboard(),
        },
        token=token,
    )


def handle_update(update: dict, token: str | None = None) -> None:
    """Process a single Telegram Update object (safe for webhook or polling)."""
    if not isinstance(update, dict):
        return
    message = update.get("message")
    if not isinstance(message, dict):
        return
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return

    text = (message.get("text") or "").strip()
    cmd = text.split(maxsplit=1)[0].lower().split("@")[0] if text else ""
    if cmd == "/start" or chat.get("type") == "private":
        send_mini_app_prompt(chat_id, token=token)


def setup_bot(mini_app_url: str | None = None, token: str | None = None) -> None:
    """Configure bot menu button (Mini App) and /start command."""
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
            ]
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
                {"offset": offset, "timeout": 25, "allowed_updates": ["message"]},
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
    parser.add_argument("--setup", action="store_true", help="Configure menu button and /start command")
    parser.add_argument("--set-webhook", metavar="URL", nargs="?", const="", help="Set Telegram webhook URL")
    parser.add_argument("--delete-webhook", action="store_true", help="Remove Telegram webhook")
    args = parser.parse_args()

    if args.setup:
        setup_bot()
    elif args.set_webhook is not None:
        webhook_url = args.set_webhook.strip() or f"{get_mini_app_url().rstrip('/')}/api/telegram/webhook"
        payload: dict = {"url": webhook_url, "allowed_updates": ["message"]}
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
