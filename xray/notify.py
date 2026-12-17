"""Telegram alerts for guard decisions (optional add-on allowed by the Round 2 guidelines).

Set TELEGRAM_BOT_TOKEN (from @BotFather) and TELEGRAM_CHAT_ID (where alerts go) in the environment or .env.
Without them every call is a no-op, so the app works the same with alerts off.

Find your chat id: message your bot once, then run
    python -m xray.notify --chat-id
Send a test alert:
    python -m xray.notify --test
"""
from __future__ import annotations

import os
import sys

import httpx

from . import config

API = "https://api.telegram.org/bot{token}/{method}"


def _env() -> tuple[str | None, str | None]:
    try:
        from dotenv import load_dotenv

        load_dotenv(config.ROOT / ".env")
    except ImportError:
        pass
    return os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")


def enabled() -> bool:
    token, chat = _env()
    return bool(token and chat)


def format_alert(entry: dict) -> str:
    """One guard decision as a short plain-text alert: the same five fields the web page shows."""
    head = {"blocked": "⛔ Copy paused"}.get(entry.get("action", ""), "✅ Guard acted")
    if "error" in entry.get("action", ""):
        head = "⚠️ Order not placed"
    lines = [f"{head}: {entry.get('strategy', '')}",
             f"Trader: {entry.get('trader', '-')}",
             f"Detected: {entry.get('detected', '-')}",
             f"Decision: {entry.get('decision', '-')}",
             f"Why: {entry.get('why', '-')}",
             f"Action: {entry.get('action', '-')}"]
    return "\n".join(lines)[:3900]


def send(text: str, timeout: float = 4.0, chat: str | None = None) -> bool:
    """Send a message to `chat` (default: TELEGRAM_CHAT_ID). Returns True if Telegram accepted it.
    Never raises: alerts must not break the guard."""
    token, default_chat = _env()
    chat = chat or default_chat
    if not (token and chat):
        return False
    try:
        r = httpx.post(API.format(token=token, method="sendMessage"),
                       json={"chat_id": chat, "text": text, "disable_web_page_preview": True}, timeout=timeout)
        return r.status_code == 200 and r.json().get("ok", False)
    except Exception:
        return False


def _chat_ids() -> list[tuple[str, str]]:
    token, _ = _env()
    if not token:
        sys.exit("Set TELEGRAM_BOT_TOKEN first.")
    r = httpx.get(API.format(token=token, method="getUpdates"), timeout=10).json()
    seen = {}
    for u in r.get("result", []):
        chat = (u.get("message") or u.get("channel_post") or {}).get("chat") or {}
        if chat.get("id") is not None:
            seen[str(chat["id"])] = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
    return list(seen.items())


if __name__ == "__main__":
    if "--chat-id" in sys.argv:
        ids = _chat_ids()
        print("\n".join(f"{cid}  {name}" for cid, name in ids) or "No messages yet: send your bot any message, then retry.")
    elif "--test" in sys.argv:
        ok = send("Tail X-ray: test alert. Guard decisions will arrive here.")
        print("sent" if ok else "not sent: check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    else:
        print(__doc__)
