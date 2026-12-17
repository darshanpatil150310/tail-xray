"""Tail X-ray web app: FastAPI backend + static frontend.

Run: uvicorn app.main:app --reload
Live data: Delta public API (strategies, trade-log meta, tickers). Orders: Delta TESTNET with DELTA_API_KEY/SECRET.
Library: data/store.json, data/models/*.pkl, data/paths/*.csv from scripts/build_library.py.
"""
from __future__ import annotations

import httpx

import json
import pickle
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from xray import accounts, config, delta_public, delta_trading, notify
from xray.exit_model import features_from_path
from xray.explain import explain
from xray.guard import check, validate
from xray.scorer import score_path
from xray.value import value_summary

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Tail X-ray")
ACTIONS: deque = deque(maxlen=50)
_cache: dict = {}


def _ttl(key: str, seconds: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < seconds:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


# ---------------------------------------------------------------- library -------------------------------------
def store() -> dict:
    p = config.DATA_DIR / "store.json"
    if not p.exists():
        raise HTTPException(503, "X-ray library not built yet: run python scripts/build_library.py")
    mtime = p.stat().st_mtime
    hit = _cache.get("store")
    if hit and hit[0] == mtime:
        return hit[1]
    data = json.loads(p.read_text(encoding="utf-8"))
    _cache["store"] = (mtime, data)
    return data


def strategy(sid: int) -> dict:
    s = store()["strategies"].get(str(sid))
    if not s:
        raise HTTPException(404, f"Strategy {sid} is not an options strategy in the X-ray library")
    return s


def model(sid: int):
    key = f"model_{sid}"
    if key not in _cache:
        _cache[key] = pickle.loads((config.DATA_DIR / "models" / f"{sid}.pkl").read_bytes())
    return _cache[key]


# ---------------------------------------------------------------- live data -----------------------------------
def live_meta() -> dict:
    """Live card numbers from Delta (60 s cache). Falls back to the library snapshot if Delta is unreachable."""
    def fetch():
        strategies = {s["id"]: s for s in delta_public.list_strategies(cache=False)}
        out = {}
        for sid in store()["strategies"]:
            meta = delta_public.strategy_trades(int(sid), cache=False).get("meta", {})
            st = strategies.get(int(sid), {})
            stats = st.get("stats") or {}
            out[sid] = {"card_return_pct": float(meta.get("roi") or 0), "card_drawdown_pct": float(meta.get("max_drawdown") or 0),
                        "n_trades": int(meta.get("no_of_trades") or 0), "traders": int(stats.get("subscribers") or 0),
                        "allocated_usd": float(stats.get("aum") or 0), "tags": st.get("tags") or []}
        return {"live": True, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "data": out}

    try:
        return _ttl("live_meta", 60, fetch)
    except Exception:
        snap = {sid: {**s["meta"], "tags": []} for sid, s in store()["strategies"].items()}
        return {"live": False, "as_of": store().get("built_at"), "data": snap}


def with_live(s: dict, live: dict) -> dict:
    out = dict(s)
    out["meta"] = {**s["meta"], **live["data"].get(str(s["meta"]["id"]), {})}
    return out


# ---------------------------------------------------------------- routes ---------------------------------------
@app.get("/api/strategies")
def strategies(limit_pct: float = 20, amount: float = 500):
    try:
        amount, limit_pct = validate(amount, limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    live = live_meta()
    cards = []
    for s in store()["strategies"].values():
        s = with_live(s, live)
        d = check(s, amount, limit_pct)
        m, w = s["meta"], s.get("worst") or {}
        cards.append({
            "id": m["id"], "name": m["name"], "leverage": m["leverage"], "tags": m.get("tags", []),
            "card_return_pct": m["card_return_pct"], "card_drawdown_pct": m["card_drawdown_pct"],
            "traders": m["traders"], "allocated_usd": m["allocated_usd"],
            "worst_bad_pct": w.get("bad_pct"), "worst_likely_pct": w.get("likely_pct"), "worst_date": w.get("date"),
            "days_tested": s["days_tested"], "days_over_limit": d.days_over_limit,
            "status": {"allow": "green", "pause": "red", "not_scored": "grey"}[d.action],
            "suggested_fraction": d.suggested_fraction, "trades_learned": s["n_trades_learned"],
        })
    return {"limit_pct": limit_pct, "amount": amount, "live": live["live"], "as_of": live["as_of"],
            "built_at": store().get("built_at"), "cards": cards}


@app.get("/api/strategies/{sid}")
def strategy_detail(sid: int):
    s = with_live(strategy(sid), live_meta())
    return {k: v for k, v in s.items()}


def _day(s: dict, date: str) -> dict:
    d = next((d for d in s["days"] if d["date"] == date), None)
    if not d:
        raise HTTPException(404, f"No replay for {date}")
    return d


@app.get("/api/strategies/{sid}/replay")
def replay(sid: int, date: str | None = None, limit_pct: float = 20,
           size_frac: float = Query(1.0, gt=0, le=4)):
    s = strategy(sid)
    try:
        _, limit_pct = validate(1, limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    day = dict(_day(s, date) if date else s["worst"])
    p = pd.read_csv(config.DATA_DIR / "paths" / f"{sid}_{day['date']}.csv")
    # scale the position (P&L is linear in size); the model re-decides exits on the scaled path
    p["pnl_pct"] = (p.pnl_pct * size_frac).clip(lower=-100)
    p["pnl_worst_pct"] = (p.pnl_worst_pct * size_frac).clip(lower=-100)
    from xray.options import parse_symbol

    p.attrs.update(spot0=day["spot0"], premium_pct=day["premium_pct"] * size_frac,
                   put_strike=parse_symbol(day["put_symbol"])[2], call_strike=parse_symbol(day["call_symbol"])[2],
                   expiry=int(datetime.fromisoformat(day["expiry"]).timestamp()))
    sc = score_path(model(sid), features_from_path(p), p.pnl_worst_pct)
    day.update(likely_pct=round(sc.likely_pct, 2), bad_pct=round(sc.bad_pct, 2),
               likely_exit=datetime.fromtimestamp(int(p.time.iloc[sc.likely_idx]), timezone.utc).isoformat(),
               bad_exit=datetime.fromtimestamp(int(p.time.iloc[sc.bad_idx]), timezone.utc).isoformat(),
               premium_pct=round(day["premium_pct"] * size_frac, 3))
    breach = p[p.pnl_pct <= -limit_pct]
    return {
        "strategy": s["meta"]["name"], "day": day, "limit_pct": limit_pct, "size_frac": size_frac,
        "breach_time": int(breach.time.iloc[0]) if len(breach) else None,
        "story": explain(s["meta"]["name"], day, p, limit_pct),
        "series": {c: p[c].round(3).tolist() for c in ["time", "spot", "pnl_pct", "pnl_worst_pct", "put_mark", "call_mark"]},
        "strikes": {"put": parse_symbol(day["put_symbol"])[2], "call": parse_symbol(day["call_symbol"])[2]},
    }


@app.get("/api/strategies/{sid}/check")
def real_trade_check(sid: int):
    """Worst real trade replayed on its own legs; model trained without that day (from the library build)."""
    s = strategy(sid)
    c = s.get("worst_real_check") or {}
    if not c:
        raise HTTPException(404, "No real-trade check for this strategy")
    f = config.DATA_DIR / "train" / f"paths_{sid}.csv.gz"
    series = None
    if f.exists():
        g = pd.read_csv(f)
        g = g[g.trade_id == c["trade_id"]]
        series = {"time": g.time.tolist(), "pnl_pct": g.pnl_pct.round(3).tolist(),
                  "spot_move_pct": g.spot_move_pct.round(3).tolist()}
    return {"check": c, "out_of_sample": s.get("out_of_sample"), "series": series}


@app.get("/api/market")
def market():
    def fetch():
        out = {}
        for sym in ("BTCUSD", "ETHUSD"):
            r = delta_public.get_json(f"{config.PUBLIC_API}/v2/tickers/{sym}", cache=False).get("result", {})
            out[sym[:3]] = {"spot": float(r.get("spot_price") or 0), "mark": float(r.get("mark_price") or 0)}
        return {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "prices": out}

    try:
        return _ttl("market", 15, fetch)
    except Exception as e:
        raise HTTPException(502, f"Delta market data unavailable: {e}")


@app.get("/api/value")
def value(limit_pct: float = 20, amount: float = 500):
    try:
        amount, limit_pct = validate(amount, limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    live = live_meta()
    return value_summary([with_live(s, live) for s in store()["strategies"].values()], limit_pct, amount)


class CopyRequest(BaseModel):
    strategy_id: int
    amount: float
    limit_pct: float
    fraction: float | None = None
    go_anyway: bool = False
    keep: bool = False


def _log(entry: dict, alert: bool = False, chat: str | None = None) -> dict:
    """Record one guard decision: what the trader did, what was detected, the decision, why, and the action.
    Alerts go to the signed-in trader's own Telegram chat if they linked one, else to the server's default chat."""
    entry.setdefault("trader", "-")
    entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if alert:
        entry["alerted"] = notify.send(notify.format_alert(entry), chat=chat)
    ACTIONS.appendleft(entry)
    return entry


# ---------------------------------------------------------------- accounts -------------------------------------
COOKIE = "xray_session"


def current_user(request: Request) -> dict | None:
    try:
        return accounts.get_user(accounts.read_session(request.cookies.get(COOKIE)))
    except Exception:
        return None  # storage down: the app still works signed out


def _need_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Log in first.")
    return user


class Credentials(BaseModel):
    email: str
    password: str


def _start_session(request: Request, response: Response, user: dict) -> dict:
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, accounts.make_session(user["id"]), max_age=accounts.SESSION_DAYS * 86400,
                        httponly=True, samesite="lax", secure=secure)
    return {"user": accounts.public(user)}


def _accounts_call(fn, *args):
    try:
        return fn(*args)
    except accounts.AccountError as e:
        raise HTTPException(e.status, e.message)


@app.post("/api/account/signup")
def signup(body: Credentials, request: Request, response: Response):
    return _start_session(request, response, _accounts_call(accounts.sign_up, body.email, body.password))


@app.post("/api/account/login")
def login(body: Credentials, request: Request, response: Response):
    return _start_session(request, response, _accounts_call(accounts.log_in, body.email, body.password))


@app.post("/api/account/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"user": None}


@app.get("/api/account")
def me(request: Request):
    try:
        accounts.check_telegram_links(min_gap_s=20)
    except Exception:
        pass
    return {"user": accounts.public(current_user(request)), "bot": accounts.bot_username()}


@app.post("/api/account/telegram/start")
def telegram_start(request: Request):
    return _accounts_call(accounts.start_link, _need_user(request)["id"])


@app.post("/api/account/telegram/check")
def telegram_check(request: Request):
    user = _need_user(request)
    accounts.check_telegram_links()
    return {"user": accounts.public(accounts.get_user(user["id"]))}


@app.post("/api/account/telegram/disconnect")
def telegram_disconnect(request: Request):
    user = _need_user(request)
    accounts.unlink(user["id"])
    return {"user": accounts.public(accounts.get_user(user["id"]))}


@app.post("/api/copy")
def copy(req: CopyRequest, request: Request):
    user = current_user(request)
    chat = (user or {}).get("chat_id")
    s = with_live(strategy(req.strategy_id), live_meta())
    try:
        d = check(s, req.amount, req.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    name = s["meta"]["name"]
    if d.action == "not_scored":
        return {"decision": d.__dict__, "action": _log({
            "strategy": name, "trader": f"tried to copy ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit",
            "detected": "not enough data", "decision": "not scored", "why": d.reasons[0], "action": "none"})}
    if d.action == "pause" and req.fraction is None and not req.go_anyway:
        return {"decision": d.__dict__, "orders": [], "action": _log({
            "strategy": name, "trader": f"tried to copy ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit",
            "detected": f"worst replayed day {d.worst_bad_pct:.1f}% vs limit {d.limit_pct:.0f}%",
            "decision": "paused: copy blocked, no order sent", "why": d.reasons[0], "action": "blocked"}, alert=True, chat=chat)}
    fraction = 1.0 if (d.action == "allow" or req.go_anyway) and req.fraction is None else float(req.fraction or 0)
    if not 0 < fraction <= 1:
        raise HTTPException(422, "fraction must be between 0 and 1")
    trader = (f"chose the full ${d.amount:,.0f} anyway" if req.go_anyway
              else f"accepted ${d.amount * fraction:,.0f} ({fraction:.0%} of ${d.amount:,.0f})" if req.fraction is not None
              else f"copied ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit")
    results, error = [], None
    _sweep_demo_orders()
    try:
        client = delta_trading.TestnetClient.from_env()
        chain = delta_trading.option_chain(s["meta"]["underlying"], base=client.base)
        orders = delta_trading.resized_copy_orders(s["template"], d.amount, fraction, chain)
        for o in orders:
            placed = client.place_limit(o["symbol"], "sell", o["size"], o["limit_price"], post_only=True,
                                        client_order_id=f"{'xkeep' if req.keep else 'xray'}-{req.strategy_id}-{int(time.time())}-{o['symbol'][0]}")
            results.append({**o, "order_id": placed.get("id"), "state": placed.get("state"), "venue": "Delta testnet"})
    except delta_trading.DeltaError as e:
        error = str(e)
        if "ip_not_whitelisted" in e.body:
            error = ("Delta testnet refused the order: this API key only accepts whitelisted IPs, and this hosted "
                     "server's outbound IP changes on every request. The guard decision above still stands; "
                     "run the app from a whitelisted machine to place the resized order. (Delta: ip_not_whitelisted_for_api_key)")
    except Exception as e:  # network etc.: show it, never pretend
        error = f"Order placement failed: {e}"
    label = "go anyway (full size)" if req.go_anyway else f"copy at {fraction:.0%}"
    rejected = sum(1 for o in results if o.get("state") == "cancelled")  # post-only that would have crossed the book
    action = (f"order error: {error}" if error or not results
              else f"{len(results)} testnet orders placed" if not rejected
              else f"{len(results)} testnet orders sent, {rejected} cancelled by Delta (post-only would have crossed)")
    act = _log({"strategy": name, "trader": trader,
                "detected": f"worst replayed day {d.worst_bad_pct:.1f}% vs limit {d.limit_pct:.0f}%",
                "decision": label, "why": d.reasons[-1], "action": action},
               alert=True, chat=chat)
    return {"decision": d.__dict__, "fraction": fraction, "orders": results, "error": error, "action": act}


def _sweep_demo_orders() -> None:
    """Cancel our testnet demo orders older than 60 s. Runs on every guard action and log refresh, because a
    serverless host (Vercel) freezes the app between requests, so a background timer would never fire."""
    try:
        client = delta_trading.TestnetClient.from_env()
        client.timeout = 5  # housekeeping must never hold up a judge's click
        for oid in client.sweep_demo_orders(max_age_s=60):
            _log({"strategy": "-", "detected": "-", "decision": "-", "why": "demo orders are cancelled after 60 s",
                  "action": f"testnet order {oid} cancelled"})
    except Exception:
        pass  # no key configured, or Delta unreachable: nothing to sweep


@app.get("/api/egress-ip")
def egress_ip():
    """The public IP this server uses for outbound calls, i.e. the address Delta's key whitelist must allow."""
    try:
        return {"ip": httpx.get("https://api.ipify.org", timeout=10).text.strip()}
    except Exception as e:
        raise HTTPException(502, f"Could not look up the outbound IP: {e}")


@app.get("/api/alerts")
def alerts_status(request: Request):
    """Whether Telegram alerts are configured on this server (never returns the token or chat id)."""
    user = current_user(request)
    return {"telegram": notify.enabled() or bool(user and user.get("chat_id")),
            "personal": bool(user and user.get("chat_id"))}


@app.post("/api/alerts/test")
def alerts_test():
    if not notify.enabled():
        raise HTTPException(409, "Telegram alerts are off: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    return {"sent": notify.send("Tail X-ray: test alert from the web app. Guard decisions will arrive here.")}


@app.get("/api/actions")
def actions():
    _sweep_demo_orders()
    try:
        accounts.check_telegram_links(min_gap_s=20)  # picks up /disconnect (and late link codes) from the bot
    except Exception:
        pass
    return list(ACTIONS)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
