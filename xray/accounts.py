"""User accounts and per-user Telegram linking.

Storage: Postgres when DATABASE_URL is set (e.g. a free Neon database added from Vercel's Storage tab),
otherwise a local SQLite file (data/users.db, or /tmp on Vercel where only /tmp is writable and resets).

Passwords are hashed with scrypt and a random salt. Sessions are a signed cookie (HMAC-SHA256 with
SESSION_SECRET), so no session table is needed.

Telegram linking: the app gives the user a one-time code and a t.me/<bot>?start=<code> link. Opening it makes
Telegram send "/start <code>" to the bot; check_telegram_links() reads the bot's updates, matches the code and
stores that chat id on the user. From then on that user's guard alerts go to their own chat.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time

import httpx

from . import config, notify

SESSION_DAYS = 30
CODE_TTL_S = 15 * 60
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ---------------------------------------------------------------- storage --------------------------------------
def _url() -> str | None:
    notify._env()  # loads .env
    return os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")


def _sqlite_path() -> str:
    if os.environ.get("VERCEL"):
        return "/tmp/users.db"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    return str(config.DATA_DIR / "users.db")


_ready: set = set()


def _connect():
    url = _url()
    if url:
        import psycopg  # only needed when a Postgres URL is configured

        conn, pg = psycopg.connect(url, connect_timeout=8), True
    else:
        conn, pg = sqlite3.connect(_sqlite_path(), timeout=10), False
    key = url or _sqlite_path()
    if key not in _ready:
        id_col = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        conn.execute(f"""CREATE TABLE IF NOT EXISTS users (
            id {id_col}, email TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL, chat_id TEXT,
            tg_name TEXT, link_code TEXT, link_code_at BIGINT, created_at BIGINT NOT NULL)""")
        conn.commit()
        _ready.add(key)
    return conn, pg


def _q(sql: str, args: tuple = (), one: bool = False, write: bool = False):
    conn, pg = _connect()
    try:
        cur = conn.execute(sql.replace("?", "%s") if pg else sql, args)
        rows = cur.fetchall() if cur.description else []
        if write:
            conn.commit()
        cols = [c[0] for c in cur.description] if cur.description else []
        out = [dict(zip(cols, r)) for r in rows]
        return (out[0] if out else None) if one else out
    finally:
        conn.close()


def backend() -> str:
    return "postgres" if _url() else "sqlite"


# ---------------------------------------------------------------- passwords + sessions -------------------------
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except Exception:
        return False


_fallback_secret = secrets.token_hex(32)


def _secret() -> bytes:
    notify._env()
    return (os.environ.get("SESSION_SECRET") or _fallback_secret).encode()


def make_session(user_id: int, now: float | None = None) -> str:
    exp = int((time.time() if now is None else now) + SESSION_DAYS * 86400)
    body = f"{user_id}.{exp}"
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_session(token: str | None, now: float | None = None) -> int | None:
    if not token:
        return None
    try:
        uid, exp, sig = token.split(".")
        good = hmac.new(_secret(), f"{uid}.{exp}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good) or int(exp) < (time.time() if now is None else now):
            return None
        return int(uid)
    except Exception:
        return None


# ---------------------------------------------------------------- users ----------------------------------------
def _clean_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 200:
        raise AccountError(422, "Enter a valid email address.")
    return email


def public(user: dict | None) -> dict | None:
    if not user:
        return None
    return {"id": user["id"], "email": user["email"], "telegram": bool(user.get("chat_id")),
            "telegram_name": user.get("tg_name")}


def sign_up(email: str, password: str) -> dict:
    email = _clean_email(email)
    if len(password or "") < 8:
        raise AccountError(422, "Use a password of at least 8 characters.")
    if _q("SELECT id FROM users WHERE email = ?", (email,), one=True):
        raise AccountError(409, "An account with this email already exists. Log in instead.")
    _q("INSERT INTO users (email, pw_hash, created_at) VALUES (?, ?, ?)",
       (email, hash_password(password), int(time.time())), write=True)
    return _q("SELECT * FROM users WHERE email = ?", (email,), one=True)


def log_in(email: str, password: str) -> dict:
    email = _clean_email(email)
    user = _q("SELECT * FROM users WHERE email = ?", (email,), one=True)
    if not user or not check_password(password or "", user["pw_hash"]):
        raise AccountError(401, "Wrong email or password.")
    return user


def get_user(user_id: int | None) -> dict | None:
    if not user_id:
        return None
    return _q("SELECT * FROM users WHERE id = ?", (user_id,), one=True)


# ---------------------------------------------------------------- telegram linking -----------------------------
_bot_name: dict = {}


def bot_username() -> str | None:
    token, _ = notify._env()
    if not token:
        return None
    if token not in _bot_name:
        try:
            r = httpx.get(notify.API.format(token=token, method="getMe"), timeout=8).json()
            _bot_name[token] = (r.get("result") or {}).get("username")
        except Exception:
            return None
    return _bot_name[token]


def start_link(user_id: int) -> dict:
    bot = bot_username()
    if not bot:
        raise AccountError(409, "Telegram is not set up on this server (TELEGRAM_BOT_TOKEN is missing).")
    code = secrets.token_hex(4)
    _q("UPDATE users SET link_code = ?, link_code_at = ? WHERE id = ?", (code, int(time.time()), user_id), write=True)
    return {"code": code, "bot": bot, "url": f"https://t.me/{bot}?start={code}"}


_last_check = [0.0]


def check_telegram_links(min_gap_s: float = 0) -> int:
    """Read the bot's pending messages: link any '/start <code>' (or a bare code) to its user, and unlink the chat
    on '/disconnect'. Returns how many were linked. min_gap_s skips the call if one ran that recently."""
    if time.time() - _last_check[0] < min_gap_s:
        return 0
    _last_check[0] = time.time()
    token, _ = notify._env()
    if not token:
        return 0
    try:
        r = httpx.get(notify.API.format(token=token, method="getUpdates"), params={"timeout": 0}, timeout=8).json()
    except Exception:
        return 0
    updates, linked, last = r.get("result", []), 0, None
    for u in updates:
        last = u.get("update_id", last)
        msg = u.get("message") or {}
        text = (msg.get("text") or "").strip().lower()
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if text.startswith("/disconnect") and chat_id:
            gone = _q("SELECT email FROM users WHERE chat_id = ?", (chat_id,))
            _q("UPDATE users SET chat_id = NULL, tg_name = NULL WHERE chat_id = ?", (chat_id,), write=True)
            notify.send(("Disconnected: " + ", ".join(g["email"] for g in gone) + " will no longer get alerts here.")
                        if gone else "This chat is not connected to any Tail X-ray account.", chat=chat_id)
            continue
        # "/start <code>" from the deep link, or the code typed as a plain message (if the Start button didn't send it)
        m = re.search(r"\b([0-9a-f]{8})\b", text)
        if not m:
            if chat_id and text:
                notify.send("To connect, use Connect Telegram on the Tail X-ray site and send me the code it shows. "
                            "Send /disconnect to stop alerts.", chat=chat_id)
            continue
        user = _q("SELECT * FROM users WHERE link_code = ?", (m.group(1),), one=True)
        if not user or time.time() - (user.get("link_code_at") or 0) > CODE_TTL_S:
            continue
        chat = msg.get("chat") or {}
        name = chat.get("username") or chat.get("first_name") or ""
        _q("UPDATE users SET chat_id = ?, tg_name = ?, link_code = NULL WHERE id = ?",
           (str(chat.get("id")), name, user["id"]), write=True)
        notify.send(f"Connected: Tail X-ray guard alerts for {user['email']} will arrive here. "
                    "Send /disconnect any time to stop them.", chat=str(chat.get("id")))
        linked += 1
    if last is not None:  # mark these updates as read so they are not processed twice
        try:
            httpx.get(notify.API.format(token=token, method="getUpdates"), params={"offset": last + 1, "timeout": 0}, timeout=8)
        except Exception:
            pass
    return linked


def unlink(user_id: int) -> None:
    _q("UPDATE users SET chat_id = NULL, tg_name = NULL WHERE id = ?", (user_id,), write=True)
