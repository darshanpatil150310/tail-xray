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
import json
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
        # A trader's own data: their strategies (spec + last replay summary), their settings, their decisions.
        conn.execute(f"""CREATE TABLE IF NOT EXISTS strategies (
            id {id_col}, user_id INTEGER NOT NULL, name TEXT NOT NULL, spec TEXT NOT NULL, summary TEXT,
            created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS prefs (
            user_id INTEGER PRIMARY KEY, limit_pct DOUBLE PRECISION, amount DOUBLE PRECISION)""")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS decisions (
            id {id_col}, user_id INTEGER, entry TEXT NOT NULL, at BIGINT NOT NULL)""")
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


JUDGE_EMAIL = "judge@tailxray.app"
JUDGE_SEED = [
    {"name": "BTC short strangle", "underlying": "BTC", "leverage": 10, "entry_ist": "10:00", "stop_loss_pct": 15,
     "take_profit_pct": 0, "legs": [{"kind": "put", "side": "sell", "dist_pct": -3}, {"kind": "call", "side": "sell", "dist_pct": 3}]},
    {"name": "ETH iron condor", "underlying": "ETH", "leverage": 8, "entry_ist": "09:30", "stop_loss_pct": 0,
     "take_profit_pct": 0, "legs": [{"kind": "put", "side": "sell", "dist_pct": -2}, {"kind": "put", "side": "buy", "dist_pct": -5},
                                    {"kind": "call", "side": "sell", "dist_pct": 2}, {"kind": "call", "side": "buy", "dist_pct": 5}]},
]


def judge_user() -> dict:
    """One shared demo account for judges: no sign-up, two saved strategies and a 15% limit ready to try.
    Its password is random and never shown: the only way in is the Judge mode button."""
    import secrets

    user = _q("SELECT * FROM users WHERE email = ?", (JUDGE_EMAIL,), one=True)
    if not user:
        _q("INSERT INTO users (email, pw_hash, created_at) VALUES (?, ?, ?)",
           (JUDGE_EMAIL, hash_password(secrets.token_urlsafe(24)), int(time.time())), write=True)
        user = _q("SELECT * FROM users WHERE email = ?", (JUDGE_EMAIL,), one=True)
    if not list_strategies(user["id"]):
        for spec in JUDGE_SEED:
            save_strategy(user["id"], spec, None)
    if not get_prefs(user["id"]):
        save_prefs(user["id"], 15, 500)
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


def handle_update(u: dict) -> int:
    """One message to the bot (from the webhook or from polling): link '/start <code>' (or a bare code) to its
    user, or unlink the chat on '/disconnect'. Returns 1 if it linked an account."""
    msg = u.get("message") or {}
    text = (msg.get("text") or "").strip().lower()
    chat = msg.get("chat") or {}
    chat_id = str(chat.get("id", ""))
    if not chat_id:
        return 0
    if text.startswith("/disconnect"):
        gone = _q("SELECT email FROM users WHERE chat_id = ?", (chat_id,))
        _q("UPDATE users SET chat_id = NULL, tg_name = NULL WHERE chat_id = ?", (chat_id,), write=True)
        notify.send(("Disconnected: " + ", ".join(g["email"] for g in gone) + " will no longer get alerts here.")
                    if gone else "This chat is not connected to any Tail X-ray account.", chat=chat_id)
        return 0
    # "/start <code>" from the deep link, or the code typed as a plain message (if the Start button didn't send it)
    m = re.search(r"\b([0-9a-f]{8})\b", text)
    if not m:
        if text:
            notify.send("To connect, use Connect Telegram on the Tail X-ray site and send me the code it shows. "
                        "Send /disconnect to stop alerts.", chat=chat_id)
        return 0
    user = _q("SELECT * FROM users WHERE link_code = ?", (m.group(1),), one=True)
    if not user or time.time() - (user.get("link_code_at") or 0) > CODE_TTL_S:
        notify.send("That code has expired or is wrong. Press Connect Telegram on the site again for a new one.", chat=chat_id)
        return 0
    name = chat.get("username") or chat.get("first_name") or ""
    _q("UPDATE users SET chat_id = ?, tg_name = ?, link_code = NULL WHERE id = ?", (chat_id, name, user["id"]), write=True)
    notify.send(f"Connected: Tail X-ray guard alerts for {user['email']} will arrive here. "
                "Send /disconnect any time to stop them.", chat=chat_id)
    return 1


def webhook_secret() -> str | None:
    """The secret Telegram sends back in X-Telegram-Bot-Api-Secret-Token, derived from the bot token so no extra
    setting is needed. Only Telegram (which we gave it to in setWebhook) and this server know it."""
    token, _ = notify._env()
    return hmac.new(token.encode(), b"tail-xray-webhook", hashlib.sha256).hexdigest()[:48] if token else None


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
    if not r.get("ok"):  # 409: a webhook is set, so Telegram pushes updates to /api/telegram/webhook instead
        _last_check[0] = time.time() + 600
        return 0
    updates, linked, last = r.get("result", []), 0, None
    for u in updates:
        last = u.get("update_id", last)
        linked += handle_update(u)
    if last is not None:  # mark these updates as read so they are not processed twice
        try:
            httpx.get(notify.API.format(token=token, method="getUpdates"), params={"offset": last + 1, "timeout": 0}, timeout=8)
        except Exception:
            pass
    return linked


def unlink(user_id: int) -> None:
    _q("UPDATE users SET chat_id = NULL, tg_name = NULL WHERE id = ?", (user_id,), write=True)


# ---------------------------------------------------------------- the trader's own data ------------------------
MAX_STRATEGIES = 50


def _strategy_row(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "spec": json.loads(r["spec"]),
            "summary": json.loads(r["summary"]) if r.get("summary") else None,
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def list_strategies(user_id: int) -> list[dict]:
    rows = _q("SELECT * FROM strategies WHERE user_id = ? ORDER BY updated_at DESC", (user_id,))
    return [_strategy_row(r) for r in rows]


def save_strategy(user_id: int, spec: dict, summary: dict | None, strategy_id: int | None = None) -> dict:
    now, name = int(time.time()), spec.get("name") or "My strategy"
    if strategy_id:
        if not _q("SELECT id FROM strategies WHERE id = ? AND user_id = ?", (strategy_id, user_id), one=True):
            raise AccountError(404, "That strategy is not in your account.")
        _q("UPDATE strategies SET name = ?, spec = ?, summary = ?, updated_at = ? WHERE id = ? AND user_id = ?",
           (name, json.dumps(spec), json.dumps(summary) if summary else None, now, strategy_id, user_id), write=True)
        sid = strategy_id
    else:
        n = _q("SELECT COUNT(*) AS n FROM strategies WHERE user_id = ?", (user_id,), one=True)
        if n and n["n"] >= MAX_STRATEGIES:
            raise AccountError(409, f"You can keep up to {MAX_STRATEGIES} strategies. Delete one first.")
        _q("INSERT INTO strategies (user_id, name, spec, summary, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
           (user_id, name, json.dumps(spec), json.dumps(summary) if summary else None, now, now), write=True)
        sid = _q("SELECT id FROM strategies WHERE user_id = ? AND created_at = ? ORDER BY id DESC",
                 (user_id, now), one=True)["id"]
    return _strategy_row(_q("SELECT * FROM strategies WHERE id = ?", (sid,), one=True))


def delete_strategy(user_id: int, strategy_id: int) -> None:
    _q("DELETE FROM strategies WHERE id = ? AND user_id = ?", (strategy_id, user_id), write=True)


def get_prefs(user_id: int) -> dict | None:
    r = _q("SELECT limit_pct, amount FROM prefs WHERE user_id = ?", (user_id,), one=True)
    return {"limit_pct": r["limit_pct"], "amount": r["amount"]} if r else None


def save_prefs(user_id: int, limit_pct: float, amount: float) -> None:
    _q("DELETE FROM prefs WHERE user_id = ?", (user_id,), write=True)
    _q("INSERT INTO prefs (user_id, limit_pct, amount) VALUES (?, ?, ?)", (user_id, limit_pct, amount), write=True)


def log_decision(user_id: int | None, entry: dict) -> None:
    _q("INSERT INTO decisions (user_id, entry, at) VALUES (?, ?, ?)", (user_id, json.dumps(entry), int(time.time())),
       write=True)


def recent_decisions(user_id: int | None, limit: int = 30) -> list[dict]:
    rows = (_q("SELECT entry FROM decisions WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)) if user_id
            else _q("SELECT entry FROM decisions WHERE user_id IS NULL ORDER BY id DESC LIMIT ?", (limit,)))
    return [json.loads(r["entry"]) for r in rows]
