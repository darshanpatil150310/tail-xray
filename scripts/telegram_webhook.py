"""Point the Telegram bot at the live site's webhook (run once after deploying), or show its status.

Run: .venv/Scripts/python.exe scripts/telegram_webhook.py [--base https://tail-xray.vercel.app] [--info] [--off]
Needs TELEGRAM_BOT_TOKEN in .env: the same token as on Vercel, because the webhook secret is derived from it.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv  # noqa: E402

from xray import accounts, config, notify  # noqa: E402

load_dotenv(config.ROOT / ".env")


def call(method: str, **params) -> dict:
    token, _ = notify._env()
    if not token:
        sys.exit("Set TELEGRAM_BOT_TOKEN in .env first.")
    return httpx.post(notify.API.format(token=token, method=method), json=params, timeout=15).json()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://tail-xray.vercel.app")
    ap.add_argument("--info", action="store_true", help="only show the current webhook")
    ap.add_argument("--off", action="store_true", help="remove the webhook (back to polling)")
    a = ap.parse_args()
    if a.off:
        print(call("deleteWebhook"))
    elif not a.info:
        r = call("setWebhook", url=a.base.rstrip("/") + "/api/telegram/webhook", secret_token=accounts.webhook_secret(),
                 allowed_updates=["message"])
        print("setWebhook:", r.get("description", r))
    info = call("getWebhookInfo").get("result", {})
    print({k: info.get(k) for k in ("url", "pending_update_count", "last_error_message", "last_error_date")})
    print("bot:", call("getMe").get("result", {}).get("username"))


if __name__ == "__main__":
    main()
