"""Tail X-ray web app: FastAPI backend + static frontend.

Run: uvicorn app.main:app --reload
Live data: Delta public API (strategies, trade-log meta, tickers). Orders: Delta TESTNET with DELTA_API_KEY/SECRET.
Library: data/store.json, data/models/*.pkl, data/paths/*.csv from scripts/build_library.py.
"""
from __future__ import annotations

import hashlib
import hmac
import httpx

import json
import os
import pickle
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from xray import accounts, confidence, config, delta_public, delta_trading, hedge, mine, notify, watch
from xray.exit_model import features_from_path
from xray.explain import explain
from xray.guard import check, validate
from xray.scorer import score_path
from xray.value import calculator, value_summary

try:  # local runs keep keys in .env (git-ignored); on Vercel they are environment variables
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
except ImportError:
    pass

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
            "underlying": s["template"]["underlying"], "confidence": confidence.level(s), "proof": confidence.proof(s),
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
def value(limit_pct: float = 20, amount: float = 500, traders: int = Query(1000, ge=1, le=1_000_000),
          quit_pct: float = Query(30, ge=0, le=100)):
    try:
        amount, limit_pct = validate(amount, limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    live = live_meta()
    strategies = [with_live(s, live) for s in store()["strategies"].values()]
    out = value_summary(strategies, limit_pct, amount)
    out["calculator"] = calculator(out, strategies, traders, quit_pct)
    out["live_traders"] = sum(int(s["meta"].get("traders") or 0) for s in strategies)
    return out


class CopyRequest(BaseModel):
    strategy_id: int
    amount: float
    limit_pct: float
    fraction: float | None = None
    go_anyway: bool = False
    keep: bool = False
    hedge: bool = False


def _log(entry: dict, alert: bool = False, chat: str | None = None, user_id: int | None = None) -> dict:
    """Record one guard decision: what the trader did, what was detected, the decision, why, and the action.
    Alerts go to the signed-in trader's own Telegram chat if they linked one, else to the server's default chat.
    Stored in the database (the trader's own history when logged in), and in memory as a fallback."""
    entry.setdefault("trader", "-")
    entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if alert:
        entry["alerted"] = notify.send(notify.format_alert(entry), chat=chat)
    ACTIONS.appendleft(entry)
    try:
        accounts.log_decision(user_id, entry)
    except Exception:
        pass  # storage down: the decision still shows from memory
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


@app.post("/api/judge")
def judge_mode(request: Request, response: Response):
    """Judge mode: straight into a ready demo account (saved strategies, 15% limit, $500)."""
    try:
        return _start_session(request, response, accounts.judge_user())
    except Exception as e:
        raise HTTPException(503, f"Accounts are unavailable right now: {e}")


@app.get("/api/status")
def status():
    """What the live strip shows: is Delta answering, and how orders get to Delta from this server."""
    t = time.time()
    try:
        market()
        delta = {"ok": True, "ms": int((time.time() - t) * 1000)}
    except Exception:
        delta = {"ok": False}
    relay = os.environ.get("DELTA_RELAY_URL")
    has_key = bool(os.environ.get("DELTA_API_KEY")) or relay
    orders = {"mode": "relay" if relay else "direct" if has_key else "off"}
    if orders["mode"] == "direct" and os.environ.get("VERCEL"):
        # hosted without the relay: Vercel's outbound IP changes on every call, so Delta's whitelist refuses orders
        orders.update(ok=False, needs_relay=True)
    if relay:
        try:
            h = _ttl("relay_health", 30, lambda: httpx.get(relay.rstrip("/") + "/health", timeout=4).json())
            orders["ok"] = bool(h.get("ok") and h.get("key_set"))
        except Exception:
            orders["ok"] = False
    last = next((a for a in ACTIONS if "testnet orders" in a.get("action", "") or "order error" in a.get("action", "")), None)
    if last:
        orders["last"] = {"at": last["at"], "ok": "placed" in last["action"]}
    return {"delta": delta, "orders": orders, "storage": accounts.backend(), "telegram": bool(notify._env()[0]),
            "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@app.post("/api/account/login")
def login(body: Credentials, request: Request, response: Response):
    return _start_session(request, response, _accounts_call(accounts.log_in, body.email, body.password))


@app.post("/api/account/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"user": None}


@app.get("/api/account")
def me(request: Request):
    return {"user": accounts.public(current_user(request)), "bot": accounts.bot_username()}


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    """Telegram pushes every message to the bot here (set once with scripts/telegram_webhook.py), so linking and
    /disconnect happen instantly instead of waiting for someone to load the page."""
    secret = accounts.webhook_secret()
    sent = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not secret or not hmac.compare_digest(sent, secret):
        raise HTTPException(403, "not from Telegram")
    try:
        accounts.handle_update(await request.json())
    except Exception:
        pass  # always answer 200, or Telegram retries the same message forever
    return {"ok": True}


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
    chat, uid = (user or {}).get("chat_id"), (user or {}).get("id")
    s = with_live(strategy(req.strategy_id), live_meta())
    try:
        d = check(s, req.amount, req.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    name = s["meta"]["name"]
    if d.action == "not_scored":
        return {"decision": d.__dict__, "action": _log({
            "strategy": name, "trader": f"tried to copy ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit",
            "detected": "not enough data", "decision": "not scored", "why": d.reasons[0], "action": "none"}, user_id=uid)}
    detected = f"worst replayed day {d.worst_bad_pct:.1f}% vs limit {d.limit_pct:.0f}%"
    held = _watch_block()
    if held and not req.go_anyway:
        return {"decision": d.__dict__, "orders": [], "watch_block": held, "action": _log({
            "strategy": name, "trader": f"tried to copy ${d.amount:,.0f}", "detected": "open positions near the limit",
            "decision": "paused by the live watch", "why": held, "action": "blocked"}, alert=True, chat=chat, user_id=uid)}
    if req.hedge:
        h = _hedge_plan(hedge.from_template(name, s["template"]), d.worst_date, d.limit_pct)
        if not h.get("available"):
            raise HTTPException(422, h.get("why", "No hedge available."))
        spec, hf = mine.parse(h["spec"]), h["fraction"] or 0
        if hf <= 0:
            raise HTTPException(422, "Even with the hedge no size fits your limit.")
        results, error = _place(lambda c: mine.today(spec, delta_trading.option_chain(spec.underlying, base=c.base), d.amount, hf)["legs"],
                                f"xray-h{req.strategy_id}")
        act = _log({"strategy": name, "trader": f"copied ${d.amount * hf:,.0f} ({hf:.0%}) with a hedge", "detected": detected,
                    "decision": f"hedge: buy wings, size {hf:.0%}", "why": _hedge_why(h), "action": _action(results, error)},
                   alert=True, chat=chat, user_id=uid)
        return {"decision": d.__dict__, "fraction": hf, "hedge": {**h, "why": _hedge_why(h)}, "orders": results, "error": error, "action": act}
    if d.action == "pause" and req.fraction is None and not req.go_anyway:
        return {"decision": d.__dict__, "orders": [], "action": _log({
            "strategy": name, "trader": f"tried to copy ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit",
            "detected": detected, "decision": "paused: copy blocked, no order sent", "why": d.reasons[0], "action": "blocked"},
            alert=True, chat=chat, user_id=uid)}
    fraction = 1.0 if (d.action == "allow" or req.go_anyway) and req.fraction is None else float(req.fraction or 0)
    if not 0 < fraction <= 1:
        raise HTTPException(422, "fraction must be between 0 and 1")
    trader = (f"chose the full ${d.amount:,.0f} anyway" if req.go_anyway
              else f"accepted ${d.amount * fraction:,.0f} ({fraction:.0%} of ${d.amount:,.0f})" if req.fraction is not None
              else f"copied ${d.amount:,.0f} at a {d.limit_pct:.0f}% daily limit")

    def build(client):
        chain = delta_trading.option_chain(s["meta"]["underlying"], base=client.base)
        return [{**o, "side": "sell"} for o in delta_trading.resized_copy_orders(s["template"], d.amount, fraction, chain)]

    results, error = _place(build, f"{'xkeep' if req.keep else 'xray'}-{req.strategy_id}")
    label = "go anyway (full size)" if req.go_anyway else f"copy at {fraction:.0%}"
    act = _log({"strategy": name, "trader": trader, "detected": detected, "decision": label, "why": d.reasons[-1],
                "action": _action(results, error)}, alert=True, chat=chat, user_id=uid)
    return {"decision": d.__dict__, "fraction": fraction, "orders": results, "error": error, "action": act}


def _place(build, prefix: str) -> tuple[list[dict], str | None]:
    """Build the legs with a signed Delta client and place each as a post-only limit on testnet.
    Order ids starting with "xray" are demo orders, cancelled by the sweep after 60 s."""
    results, error, client = [], None, None
    _sweep_demo_orders()
    try:
        client = delta_trading.TestnetClient.from_env()
        stamp = int(time.time())
        # protection first: buys (hedge wings) go in before the options it sells
        for i, o in enumerate(sorted(build(client), key=lambda o: o["side"] != "buy")):
            placed = client.place_limit(o["symbol"], o["side"], o["size"], o["limit_price"], post_only=True,
                                        client_order_id=f"{prefix}-{stamp}-{i}")
            results.append({**o, "order_id": placed.get("id"), "product_id": placed.get("product_id", o.get("product_id")),
                            "state": placed.get("state"), "venue": "Delta testnet"})
    except delta_trading.DeltaError as e:
        error = str(e)
        if "ip_not_whitelisted" in e.body:
            error = ("Delta refused the order because this server's IP is not on the key's whitelist. Set "
                     "DELTA_RELAY_URL so orders go through the relay on a fixed Indian IP (see relay/README.md). "
                     "The guard's decision above still stands. (Delta: ip_not_whitelisted_for_api_key)")
        elif "insufficient_margin" in e.body:
            try:
                free = float(json.loads(e.body)["error"]["context"]["available_balance"])
                error = f"Delta testnet: not enough demo balance for this size (${free:,.2f} free). Lower the amount or add demo funds."
            except (ValueError, KeyError, TypeError):
                error = "Delta testnet: not enough demo balance for this size. Lower the amount or add demo funds."
    except Exception as e:  # network etc.: show it, never pretend
        error = f"Order placement failed: {e}"
    if error and results and client is not None:
        # all legs or none: a half-built position (e.g. sold options without their hedge) is never left open
        for o in results:
            try:
                client.cancel(o["order_id"], o["product_id"])
                o["state"] = "cancelled"
            except Exception:
                pass
        error += f" The {len(results)} order(s) already placed were cancelled, so nothing is left half-built."
    return results, error


def _action(results: list[dict], error: str | None) -> str:
    rejected = sum(1 for o in results if o.get("state") == "cancelled")  # post-only that would have crossed the book
    return (f"order error: {error}" if error or not results
            else f"{len(results)} testnet orders placed" if not rejected
            else f"{len(results)} testnet orders sent, {rejected} cancelled by Delta (post-only would have crossed)")


# ---------------------------------------------------------------- stress: worse than history --------------------
class StressReq(BaseModel):
    strategy_id: int | None = None
    spec: dict | None = None
    move_pct: float = 25
    amount: float = 500
    limit_pct: float = 20


@app.post("/api/stress")
def stress_test(body: StressReq):
    """Today's real position (live strikes, sizes, premiums) through a move of any size, including bigger than
    any day in the library."""
    try:
        amount, limit = validate(body.amount, body.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not 1 <= body.move_pct <= 60:
        raise HTTPException(422, "Move must be between 1% and 60%.")
    if body.strategy_id is not None:
        s = strategy(body.strategy_id)
        spec = hedge.from_template(s["meta"]["name"], s["template"])
    elif body.spec is not None:
        spec = _spec(body.spec)
    else:
        raise HTTPException(422, "Send a strategy_id or a spec.")
    try:
        chain = _ttl(f"chain_{spec.underlying}", 15, lambda: delta_trading.option_chain(spec.underlying))
        live = mine.today(spec, chain, amount)
    except Exception as e:
        raise HTTPException(502, f"Delta's live option chain is unavailable: {e}")
    out = mine.stress(live, amount, body.move_pct)
    biggest = max((d["move_pct"] for d in store()["crash_days"][spec.underlying]), default=None)
    out.update(limit_pct=limit, breaks_limit=-out["worst_pct"] > limit, biggest_real_move_pct=biggest,
               underlying=spec.underlying, legs=[{k: l[k] for k in ("symbol", "side", "size", "mark_price")} for l in live["legs"]])
    return out


# ---------------------------------------------------------------- live position watch --------------------------
WATCH: dict = {"last": None, "alerted": {}}


@app.get("/api/watch")
def watch_positions(request: Request, limit_pct: float = 20, amount: float = 500):
    """The trader's open positions on Delta testnet, checked against the limit (the page calls this every minute)."""
    try:
        amount, limit_pct = validate(amount, limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    try:
        client = delta_trading.TestnetClient.from_env()
        positions = _ttl("positions", 20, client.positions)
        spots = {k: v["spot"] for k, v in market()["prices"].items()}
    except delta_trading.DeltaError as e:
        return {"status": "unavailable", "why": f"Could not read positions from Delta: {str(e)[:200]}"}
    except Exception as e:
        return {"status": "unavailable", "why": f"Could not read positions from Delta: {e}"}
    out = watch.check(positions or [], spots, amount, limit_pct)
    out["as_of"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    WATCH["last"] = {**out, "t": time.time()}
    user = current_user(request)
    chat = (user or {}).get("chat_id")
    key = f"{chat}|{out['status']}"
    if out["status"] in ("near", "over") and time.time() - WATCH["alerted"].get(key, 0) > 1800:
        WATCH["alerted"][key] = time.time()
        _log({"strategy": "open positions", "trader": f"holds {len(out['positions'])} option legs on Delta",
              "detected": f"open P&L {out['pnl_pct']:+.1f}%, {out['crash_move_pct']:.0f}% move → {out['crash_pct']:+.1f}%",
              "decision": "new copies paused" if out["status"] == "over" else "near limit: new copies paused",
              "why": out["why"], "action": "alert sent; positions left open, you decide"},
             alert=True, chat=chat, user_id=(user or {}).get("id"))
    return out


def _watch_block() -> str | None:
    """If the last watch (under 2 min old) found open positions near or over the limit, new copies wait."""
    w = WATCH.get("last")
    if w and time.time() - w["t"] < 120 and w.get("pause_new_copies"):
        return f"New copies are paused: {w['why']}"
    return None


# ---------------------------------------------------------------- hedge ----------------------------------------
def _hedge_plan(spec: mine.Spec, worst_date: str | None, limit_pct: float) -> dict:
    if not worst_date:
        return {"available": False, "why": "No replayed crash day to hedge against."}
    key = "hedge_" + hashlib.sha1((json.dumps(spec.public(), sort_keys=True) + worst_date + f"{limit_pct:.2f}").encode()).hexdigest()
    return _ttl(key, 900, lambda: hedge.plan(spec, worst_date, limit_pct))


def _hedge_why(h: dict) -> str:
    wings = " and ".join(f"buy {w['symbol']}" for w in h["wings"])
    return (f"Replayed {h['date']} again with wings {h['width_pct']:g}% further out ({wings}): the worst minute goes from "
            f"{h['unhedged_pct']:.1f}% to {h['hedged_pct']:.1f}%"
            + (f", inside your {h['limit_pct']:.0f}% limit, at full size." if h["fits"] else
               f". With the hedge, {h['fraction']:.0%} of your size fits your {h['limit_pct']:.0f}% limit "
               f"(without it: {h['fraction_without_hedge']:.0%})."))


class HedgeReq(BaseModel):
    strategy_id: int | None = None
    spec: dict | None = None
    worst_date: str | None = None
    limit_pct: float = 20
    amount: float = 500


@app.post("/api/hedge")
def hedge_check(body: HedgeReq):
    """Price the hedge: replay the worst day with wings, then show today's wing contracts and their cost."""
    try:
        amount, limit = validate(body.amount, body.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if body.strategy_id is not None:
        s = strategy(body.strategy_id)
        d = check(s, amount, limit)
        spec, worst = hedge.from_template(s["meta"]["name"], s["template"]), d.worst_date
    elif body.spec is not None:
        spec, worst = _spec(body.spec), body.worst_date
        try:
            datetime.fromisoformat(str(worst))
        except ValueError:
            raise HTTPException(422, "worst_date must be a YYYY-MM-DD crash day")
    else:
        raise HTTPException(422, "Send a strategy_id or a spec.")
    h = dict(_hedge_plan(spec, worst, limit))
    if h.get("available"):
        h["why"] = _hedge_why(h)
        try:
            hs = mine.parse(h["spec"])
            live = mine.today(hs, _ttl(f"chain_{hs.underlying}", 15, lambda: delta_trading.option_chain(hs.underlying)), amount)
            wings = [l for l in live["legs"] if l["side"] == "buy"]
            h["today"] = {"wings": wings, "cost_usd": round(sum(l["premium_usd"] for l in wings), 2),
                          "net_premium_usd": live["net_premium_usd"]}
        except Exception as e:
            h["today_error"] = f"Delta's live option chain is unavailable: {e}"
    return h


# ---------------------------------------------------------------- X-ray your own strategy ----------------------
def _spec(raw: dict) -> mine.Spec:
    try:
        return mine.parse(raw)
    except mine.SpecError as e:
        raise HTTPException(422, str(e))


def _proof(spec: mine.Spec, date: str, exit_pct: float) -> str:
    """Signs each replayed result, so a later guard decision can trust the numbers the browser sends back
    without replaying every day again."""
    body = json.dumps(spec.public(), sort_keys=True) + f"|{date}|{exit_pct:.2f}"
    return hmac.new(accounts._secret(), body.encode(), hashlib.sha256).hexdigest()[:32]


class MineRun(BaseModel):
    spec: dict
    offset: int = 0
    count: int = 6


@app.post("/api/mine/run")
def mine_run(body: MineRun):
    spec = _spec(body.spec)
    if body.offset < 0:
        raise HTTPException(422, "offset must be 0 or more")
    out = mine.run(spec, store(), body.offset, body.count)
    for r in out["results"]:
        if "exit_pct" in r:
            r["proof"] = _proof(spec, r["date"], r["exit_pct"])
    return out


class MineToday(BaseModel):
    spec: dict
    amount: float = 500


@app.post("/api/mine/today")
def mine_today(body: MineToday):
    spec = _spec(body.spec)
    try:
        amount, _ = validate(body.amount, 20)
        chain = _ttl(f"chain_{spec.underlying}", 15, lambda: delta_trading.option_chain(spec.underlying))
        return mine.today(spec, chain, amount)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        raise HTTPException(502, f"Delta's live option chain is unavailable: {e}")


class MineCopy(BaseModel):
    spec: dict
    amount: float
    limit_pct: float
    results: list[dict]
    fraction: float | None = None
    go_anyway: bool = False
    hedge: bool = False


@app.post("/api/mine/copy")
def mine_copy(body: MineCopy, request: Request):
    """The guard on the trader's own strategy: block it, resize it, hedge it, or place it in full on Delta testnet."""
    user = current_user(request)
    chat, uid = (user or {}).get("chat_id"), (user or {}).get("id")
    spec = _spec(body.spec)
    try:
        amount, limit_pct = validate(body.amount, body.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    good = [r for r in body.results if isinstance(r, dict) and r.get("proof")
            and hmac.compare_digest(str(r["proof"]), _proof(spec, str(r.get("date")), float(r.get("exit_pct", 0))))]
    if not good:
        raise HTTPException(422, "Replay the strategy on crash days first: the guard needs those results.")
    worst = min(good, key=lambda r: float(r["exit_pct"]))
    w = float(worst["exit_pct"])
    g = mine.guard(w, limit_pct)
    name = f"{spec.name} (yours)"
    detected = f"worst of {len(good)} replayed crash days {w:.1f}% ({worst['date']}) vs limit {limit_pct:.0f}%"
    why = (f"On {worst['date']} this position, with your own exit rules, ends at {w:.1f}%: "
           + ("inside your limit." if g["action"] == "allow" else f"beyond your {limit_pct:.0f}% limit. At {g['fraction']:.0%} of the size that day stops at your limit."))
    decision = {**g, "worst_exit_pct": w, "worst_date": worst["date"], "days": len(good), "amount": amount,
                "limit_pct": limit_pct, "suggested_amount": round(amount * (g["fraction"] or 0), 2), "reasons": [why]}
    held = _watch_block()
    if held and not body.go_anyway:
        return {"decision": decision, "orders": [], "watch_block": held, "action": _log({
            "strategy": name, "trader": f"tried to place ${amount:,.0f}", "detected": "open positions near the limit",
            "decision": "paused by the live watch", "why": held, "action": "blocked"}, alert=True, chat=chat, user_id=uid)}
    if body.hedge:
        h = _hedge_plan(spec, worst["date"], limit_pct)
        if not h.get("available"):
            raise HTTPException(422, h.get("why", "No hedge available."))
        hs, hf = mine.parse(h["spec"]), h["fraction"] or 0
        if hf <= 0:
            raise HTTPException(422, "Even with the hedge no size fits your limit.")
        results, error = _place(lambda c: mine.today(hs, delta_trading.option_chain(hs.underlying, base=c.base), amount, hf)["legs"],
                                "xray-mineh")
        act = _log({"strategy": name, "trader": f"placed ${amount * hf:,.0f} ({hf:.0%}) with a hedge", "detected": detected,
                    "decision": f"hedge: buy wings, size {hf:.0%}", "why": _hedge_why(h), "action": _action(results, error)},
                   alert=True, chat=chat, user_id=uid)
        return {"decision": decision, "fraction": hf, "hedge": {**h, "why": _hedge_why(h)}, "orders": results, "error": error, "action": act}
    if g["action"] == "pause" and body.fraction is None and not body.go_anyway:
        return {"decision": decision, "orders": [], "action": _log({
            "strategy": name, "trader": f"tried to place ${amount:,.0f} at a {limit_pct:.0f}% daily limit",
            "detected": detected, "decision": "paused: order blocked, nothing sent", "why": why, "action": "blocked"},
            alert=True, chat=chat, user_id=uid)}
    fraction = 1.0 if body.fraction is None else float(body.fraction)
    if not 0 < fraction <= 1:
        raise HTTPException(422, "fraction must be between 0 and 1")
    results, error = _place(lambda c: mine.today(spec, delta_trading.option_chain(spec.underlying, base=c.base), amount, fraction)["legs"],
                            "xray-mine")
    trader = (f"chose the full ${amount:,.0f} anyway" if body.go_anyway
              else f"accepted ${amount * fraction:,.0f} ({fraction:.0%} of ${amount:,.0f})" if body.fraction is not None
              else f"placed ${amount:,.0f} at a {limit_pct:.0f}% daily limit")
    act = _log({"strategy": name, "trader": trader, "detected": detected,
                "decision": "go anyway (full size)" if body.go_anyway else f"place at {fraction:.0%}", "why": why,
                "action": _action(results, error)}, alert=True, chat=chat, user_id=uid)
    return {"decision": decision, "fraction": fraction, "orders": results, "error": error, "action": act}


# ---------------------------------------------------------------- saved strategies + settings -----------------
class MineSave(BaseModel):
    spec: dict
    summary: dict | None = None
    id: int | None = None


@app.get("/api/mine")
def mine_list(request: Request):
    return {"strategies": _accounts_call(accounts.list_strategies, _need_user(request)["id"])}


@app.post("/api/mine")
def mine_save(body: MineSave, request: Request):
    user = _need_user(request)
    spec = _spec(body.spec).public()
    summary = {k: body.summary.get(k) for k in ("days", "worst_exit_pct", "worst_date", "breaches", "limit_pct")} if body.summary else None
    return {"strategy": _accounts_call(accounts.save_strategy, user["id"], spec, summary, body.id)}


@app.delete("/api/mine/{strategy_id}")
def mine_delete(strategy_id: int, request: Request):
    accounts.delete_strategy(_need_user(request)["id"], strategy_id)
    return {"ok": True}


class Prefs(BaseModel):
    limit_pct: float
    amount: float


@app.get("/api/prefs")
def prefs_get(request: Request):
    user = current_user(request)
    return {"prefs": accounts.get_prefs(user["id"]) if user else None}


@app.post("/api/prefs")
def prefs_save(body: Prefs, request: Request):
    user = _need_user(request)
    try:
        amount, limit_pct = validate(body.amount, body.limit_pct)
    except ValueError as e:
        raise HTTPException(422, str(e))
    accounts.save_prefs(user["id"], limit_pct, amount)
    return {"prefs": {"limit_pct": limit_pct, "amount": amount}}


def _sweep_demo_orders() -> None:
    """Cancel our testnet demo orders older than 60 s. Runs on every guard action and log refresh, because a
    serverless host (Vercel) freezes the app between requests, so a background timer would never fire."""
    if time.time() - _cache.get("swept", 0) < 20:
        return  # the log refreshes every 30 s per visitor; one sweep per 20 s is plenty
    _cache["swept"] = time.time()
    if os.environ.get("VERCEL") and not os.environ.get("DELTA_RELAY_URL"):
        return  # hosted without the relay: Delta refuses this server's calls, so there is nothing to sweep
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
def actions(request: Request):
    """Logged in: your own decision history from the database. Signed out: recent decisions by signed-out visitors."""
    _sweep_demo_orders()
    user = current_user(request)
    try:
        return accounts.recent_decisions((user or {}).get("id"))
    except Exception:
        return list(ACTIONS)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/deck")
def deck():
    """The pitch deck. Not linked from the site: open /deck directly. Its numbers come from this API, live."""
    return FileResponse(STATIC / "deck.html", headers={"Cache-Control": "no-cache"})


class CachedStatic(StaticFiles):
    """Assets are loaded with ?v=N and the number changes on every release, so browsers may keep them for a year."""

    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        if r.status_code == 200:
            r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return r


app.add_middleware(GZipMiddleware, minimum_size=800)
app.mount("/static", CachedStatic(directory=STATIC), name="static")
