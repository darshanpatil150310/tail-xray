"""Hedge, live watch, confidence, stress, money calculator, relay and judge mode."""
import hashlib
import hmac
import json
import time
from datetime import date

import pandas as pd
import pytest

from tests.test_api import client  # noqa: F401
from xray import confidence, delta_trading, hedge, mine, value, watch

SPEC = mine.parse({"name": "S", "underlying": "BTC", "leverage": 10, "entry_ist": "10:00",
                   "legs": [{"kind": "put", "side": "sell", "dist_pct": -1}, {"kind": "call", "side": "sell", "dist_pct": 1}]})


# ---------------------------------------------------------------- hedge
def _fake_path(spec, d):
    """Sold legs lose 60% at the worst minute; each wing gives back more the closer it is."""
    sold, wings = [l for l in spec.legs if l.side == "sell"], [l for l in spec.legs if l.side == "buy"]
    back = sum(max(0, 50 - 8 * (abs(w.dist_pct) - 1)) for w in wings) / max(1, len(wings)) if wings else 0
    worst = -60 + back
    p = pd.DataFrame({"time": [0, 60, 120], "spot": [1, 1, 1], "pnl_pct": [0, worst, worst / 2], "pnl_worst_pct": [0, worst, worst / 2]})
    legs = [{"symbol": f"{'P' if l.kind == 'put' else 'C'}-BTC-{i}-050824", "side": l.side, "kind": l.kind, "premium": 1.0, "strike": 1.0}
            for i, l in enumerate(sold + wings)]
    return p, legs


def test_wings_sit_beyond_each_sold_strike():
    s = hedge.with_wings(SPEC, 3)
    assert [(l.kind, l.side, l.dist_pct) for l in s.legs[2:]] == [("put", "buy", -4), ("call", "buy", 4)]


def test_hedge_picks_the_widest_wing_that_fits(monkeypatch):
    monkeypatch.setattr(mine, "path_for_day", _fake_path)
    h = hedge.plan(SPEC, "2024-08-05", 35)
    # wing 1.5 -> -22, 3 -> -34, 5 -> -50: both 1.5 and 3 fit a 35% limit; the widest (cheapest) is 3
    assert h["available"] and h["fits"] and h["width_pct"] == 3.0 and h["fraction"] == 1.0
    assert h["unhedged_pct"] == -60 and h["hedged_pct"] == -34
    tight = hedge.plan(SPEC, "2024-08-05", 5)
    assert not tight["fits"] and 0 < tight["fraction"] < 1 and tight["fraction"] > tight["fraction_without_hedge"]


def test_nothing_to_hedge_for_a_long_position():
    long = mine.parse({"name": "L", "underlying": "BTC", "leverage": 1, "entry_ist": "10:00",
                       "legs": [{"kind": "put", "side": "buy", "dist_pct": -1}]})
    assert hedge.plan(long, "2024-08-05", 20)["available"] is False


def test_template_becomes_a_spec():
    s = hedge.from_template("X", {"underlying": "BTC", "entry_minute_utc": 270, "entry_day_offset": 0,
                                  "put_dist_pct": -0.4, "call_dist_pct": 0.4, "size_mult": 12.5})
    assert s.entry_ist == "10:00" and s.leverage == 12.5 and [l.side for l in s.legs] == ["sell", "sell"]


# ---------------------------------------------------------------- watch
def _pos(sym, size, mark, pnl):
    return {"product_symbol": sym, "size": size, "entry_price": "100", "mark_price": str(mark), "unrealized_pnl": str(pnl),
            "product": {"contract_value": "0.001"}}


def test_watch_pauses_on_real_loss_and_only_warns_on_the_crash_view():
    short = [_pos("P-BTC-45000-171226", -68, 120, 2), _pos("C-BTC-45400-171226", -68, 30, 1)]
    w = watch.check(short, {"BTC": 45100}, 500, 20)
    assert w["status"] == "exposed" and w["pause_new_copies"] is False and w["crash_pct"] < -20
    losing = [_pos("P-BTC-45000-171226", -68, 120, -90)]
    assert watch.check(losing, {"BTC": 45100}, 500, 20)["status"] == "near"
    assert watch.check(losing, {"BTC": 45100}, 400, 20)["pause_new_copies"] is True
    assert watch.check([], {"BTC": 45100}, 500, 20)["status"] == "flat"


def test_watch_blocks_new_copies_when_over(client, monkeypatch):  # noqa: F811
    from app import main

    main.WATCH["last"] = {"t": time.time(), "pause_new_copies": True, "why": "Open P&L -30%"}
    r = client.post("/api/copy", json={"strategy_id": 2, "amount": 500, "limit_pct": 20}).json()
    assert r["watch_block"] and r["orders"] == [] and r["action"]["action"] == "blocked"
    main.WATCH["last"] = None


# ---------------------------------------------------------------- confidence, stress, value
def test_confidence_levels():
    hi = {"enough_data": True, "n_trades_learned": 204, "correlation": 0.89, "share_real_ge_bad": 1.0, "out_of_sample": {}}
    assert confidence.level(hi)["level"] == "high"
    assert confidence.level({**hi, "correlation": 0.38})["level"] == "low"
    miss = {**hi, "out_of_sample": {"real_pct": -40, "bad_pct": -10}}
    assert confidence.level(miss)["level"] == "low"
    assert confidence.proof({"worst_real_check": {"day": "2026-02-05", "bad_pct": -41.95, "real_pct": -44.42}})["gap_pts"] == 2.47


def test_stress_settles_at_intrinsic_value():
    live = {"spot": 100.0, "expiry": "x", "legs": [{"kind": "put", "side": "sell", "strike": 95.0, "size": 10, "notional_usd": 1000.0, "premium_usd": 10.0}]}
    s = mine.stress(live, 1000, 10)  # 10 contracts x cv 1 x (95 - 90) = 50 paid, 10 received, fee 0.3
    assert s["down_pct"] == pytest.approx(-4.03) and s["up_pct"] == pytest.approx(0.97) and s["side"] == "down"


def test_calculator_scales_with_traders_and_quit_rate():
    strategies = [{"meta": {"id": 1, "traders": 30}}, {"meta": {"id": 2, "traders": 10}}]
    summary = {"rows": [{"id": 1, "action": "pause", "fraction": 0.5, "fee_per_day_full_usd": 2.0, "fee_per_day_resized_usd": 1.0},
                        {"id": 2, "action": "allow", "fraction": 1.0, "fee_per_day_full_usd": 1.0, "fee_per_day_resized_usd": None}]}
    c = value.calculator(summary, strategies, 1000, 40)
    assert c["at_risk_traders"] == 750 and c["kept_traders"] == 300
    assert c["fees_saved_per_year_usd"] == pytest.approx(300 * 2.0 * 365)
    assert value.calculator(summary, strategies, 2000, 40)["kept_traders"] == 600


def test_value_endpoint_has_calculator(client):  # noqa: F811
    v = client.get("/api/value", params={"limit_pct": 20, "traders": 500, "quit_pct": 50}).json()
    assert v["calculator"]["traders"] == 500 and "live_traders" in v
    assert client.get("/api/value", params={"traders": 0}).status_code == 422


# ---------------------------------------------------------------- relay
def test_relay_client_signs_requests_and_never_sends_the_token(monkeypatch):
    monkeypatch.setenv("DELTA_RELAY_URL", "http://relay:8787")
    monkeypatch.setenv("RELAY_TOKEN", "tok")
    sent = {}

    class R:
        status_code = 200

        def json(self):
            return {"status": 200, "body": json.dumps({"result": {"id": 7, "state": "open"}})}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, body=json, headers=headers)
        return R()

    monkeypatch.setattr(delta_trading.httpx, "post", fake_post)
    c = delta_trading.TestnetClient.from_env()
    assert c.place_limit("P-BTC-1-171226", "sell", 1, "5")["id"] == 7
    h, b = sent["headers"], sent["body"]
    assert sent["url"] == "http://relay:8787/delta" and "tok" not in json.dumps(sent)
    good = hmac.new(b"tok", (h["X-Relay-Ts"] + b["method"] + b["path"] + b["query"] + b["body"]).encode(), hashlib.sha256).hexdigest()
    assert h["X-Relay-Sig"] == good


def test_relay_server_checks_signature_and_paths():
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location("relay", pathlib.Path(__file__).parents[1] / "relay" / "relay.py")
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    sig = relay.relay_signature("t", "1", "POST", "/v2/orders", "", "{}")
    assert sig == hmac.new(b"t", b"1POST/v2/orders{}", hashlib.sha256).hexdigest()
    assert ("POST", "/v2/orders") in relay.ALLOWED and ("GET", "/v2/wallet/transactions") not in relay.ALLOWED


# ---------------------------------------------------------------- judge mode + status
def test_judge_mode_opens_a_ready_account(client):  # noqa: F811
    r = client.post("/api/judge")
    assert r.status_code == 200 and r.json()["user"]["email"] == "judge@tailxray.app"
    assert len(client.get("/api/mine").json()["strategies"]) == 2
    assert client.get("/api/prefs").json()["prefs"]["limit_pct"] == 15
    client.post("/api/judge")  # twice: still one account, not re-seeded
    assert len(client.get("/api/mine").json()["strategies"]) == 2


def test_status_reports_order_route(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("DELTA_RELAY_URL", raising=False)
    monkeypatch.delenv("DELTA_API_KEY", raising=False)
    s = client.get("/api/status").json()
    assert s["orders"]["mode"] == "off" and s["storage"] == "sqlite"
    monkeypatch.setenv("DELTA_API_KEY", "k")
    monkeypatch.setenv("VERCEL", "1")
    hosted = client.get("/api/status").json()["orders"]
    assert hosted["mode"] == "direct" and hosted["needs_relay"] and hosted["ok"] is False
    monkeypatch.delenv("VERCEL")
    assert "needs_relay" not in client.get("/api/status").json()["orders"]


def test_telegram_webhook_needs_the_secret_and_links_accounts(client, monkeypatch):  # noqa: F811
    from xray import accounts, notify

    monkeypatch.setattr(notify, "_env", lambda: ("123:abc", None))
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, chat=None: sent.append((chat, text)) or True)
    msg = {"update_id": 1, "message": {"text": "/disconnect", "chat": {"id": 77}}}
    assert client.post("/api/telegram/webhook", json=msg).status_code == 403
    assert client.post("/api/telegram/webhook", json=msg, headers={"X-Telegram-Bot-Api-Secret-Token": "nope"}).status_code == 403
    ok = {"X-Telegram-Bot-Api-Secret-Token": accounts.webhook_secret()}
    assert client.post("/api/telegram/webhook", json=msg, headers=ok).json() == {"ok": True}
    assert sent and sent[-1][0] == "77" and "not connected" in sent[-1][1]
    client.post("/api/account/signup", json={"email": "tg@example.com", "password": "longenough1"})
    code = client.post("/api/account/telegram/start").json()["code"]
    client.post("/api/telegram/webhook", json={"update_id": 2, "message": {"text": f"/start {code}", "chat": {"id": 88, "username": "riya"}}}, headers=ok)
    assert client.get("/api/account").json()["user"]["telegram"]
    assert "Connected" in sent[-1][1]


def test_static_files_are_cached_and_compressed(client):  # noqa: F811
    r = client.get("/static/style.css", headers={"Accept-Encoding": "gzip"})
    assert "immutable" in r.headers["cache-control"] and r.headers.get("content-encoding") == "gzip"
    assert client.get("/").headers["cache-control"] == "no-cache"


def test_deck_is_served_but_not_linked_from_the_site(client):  # noqa: F811
    deck = client.get("/deck")
    assert deck.status_code == 200 and "noindex" in deck.text and "/api/strategies" in deck.text
    assert "/deck" not in client.get("/").text


def test_post_only_prices_rest_on_the_book():
    chain = [{"symbol": "P-BTC-44000-171226", "contract_type": "put_options", "strike_price": "44000", "mark_price": "10",
              "spot_price": "45000", "contract_value": "0.001", "tick_size": "0.5", "product_id": 1}]
    from datetime import datetime, timezone

    buy = mine.parse({"name": "b", "underlying": "BTC", "leverage": 1, "entry_ist": "10:00", "legs": [{"kind": "put", "side": "buy", "dist_pct": -2}]})
    sell = mine.parse({"name": "s", "underlying": "BTC", "leverage": 1, "entry_ist": "10:00", "legs": [{"kind": "put", "side": "sell", "dist_pct": -2}]})
    now = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
    assert float(mine.today(buy, chain, 500, now=now)["legs"][0]["limit_price"]) < 10
    assert float(mine.today(sell, chain, 500, now=now)["legs"][0]["limit_price"]) > 10
    void = date  # keep import used
    assert void
