"""X-ray your own strategy: spec validation, exit rules, the guard, today's live legs, and the saved-data routes."""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from tests.test_api import client  # noqa: F401  (shared fixture: offline store, SQLite accounts, no real Telegram)
from xray import config, delta_trading, mine

SPEC = {"name": "Strangle", "underlying": "BTC", "leverage": 10, "entry_ist": "10:00", "stop_loss_pct": 15,
        "take_profit_pct": 0, "legs": [{"kind": "put", "side": "sell", "dist_pct": -3}, {"kind": "call", "side": "sell", "dist_pct": 3}]}


def test_parse_validates_every_field():
    s = mine.parse(SPEC)
    assert s.entry_minute_utc == 270 and s.entry_day_offset == 0  # 10:00 IST = 04:30 UTC, same day
    night = mine.parse({**SPEC, "entry_ist": "21:15"})
    assert night.entry_day_offset == -1 and night.entry_minute_utc == 15 * 60 + 45  # evening before
    for bad in ({"underlying": "SOL"}, {"leverage": 99}, {"entry_ist": "25:00"}, {"entry_ist": "17:30"}, {"legs": []},
                {"legs": [{"kind": "put", "side": "short", "dist_pct": 1}]}, {"stop_loss_pct": -1}, {"legs": SPEC["legs"] * 3}):
        with pytest.raises(mine.SpecError):
            mine.parse({**SPEC, **bad})


def _path(pnl, worst=None):
    return pd.DataFrame({"time": [60 * i for i in range(len(pnl))], "pnl_pct": pnl, "pnl_worst_pct": worst or pnl})


def test_stop_fills_a_minute_late_at_the_worst_price():
    ex = mine.apply_exits(_path([0, -5, -16, -30, -10], [0, -6, -18, -34, -12]), mine.parse(SPEC))
    assert ex["exit_reason"] == "stop loss" and ex["exit_idx"] == 3 and ex["exit_pct"] == -34


def test_take_profit_and_hold_to_expiry():
    s = mine.parse({**SPEC, "stop_loss_pct": 0, "take_profit_pct": 4})
    assert mine.apply_exits(_path([0, 2, 5, -50]), s) == {"exit_idx": 2, "exit_pct": 5.0, "exit_reason": "take profit"}
    s = mine.parse({**SPEC, "stop_loss_pct": 0})
    assert mine.apply_exits(_path([0, -40, 3]), s)["exit_reason"] == "held to expiry"


def test_guard_pauses_and_offers_the_size_that_fits():
    assert mine.guard(-10, 20) == {"action": "allow", "fraction": 1.0}
    assert mine.guard(-40, 20) == {"action": "pause", "fraction": 0.5}
    assert mine.guard(None, 20)["action"] == "not_scored"


def _chain(spot=58000.0):
    exp = "171226"
    rows = []
    for k in range(54000, 62001, 200):
        for typ, p in (("put_options", "P"), ("call_options", "C")):
            rows.append({"symbol": f"{p}-BTC-{k}-{exp}", "contract_type": typ, "strike_price": str(k), "mark_price": "50",
                         "spot_price": str(spot), "contract_value": "0.001", "tick_size": "0.1", "product_id": k})
    return rows


def test_today_picks_live_strikes_and_contracts():
    t = mine.today(mine.parse(SPEC), _chain(), amount=500, now=datetime(2026, 12, 17, 6, tzinfo=timezone.utc))
    put, call = t["legs"]
    assert put["symbol"] == "P-BTC-56200-171226" and call["symbol"] == "C-BTC-59800-171226"  # nearest to -3% / +3%
    assert put["size"] == 86  # 500 * 10 / (58000 * 0.001)
    assert t["net_premium_usd"] == pytest.approx(2 * 86 * 0.001 * 50)


def _fake_path(spec, d):
    p = pd.DataFrame({"time": [1722830400 + 60 * i for i in range(6)], "spot": [58000] * 6,
                      "pnl_pct": [0, -5, -16, -30, -20, -10], "pnl_worst_pct": [0, -6, -18, -34, -22, -12]})
    p.attrs.update(spot0=58000.0, entry=1722830400, expiry=1722830700)
    return p, [{"symbol": "P-BTC-56200-050824", "side": "sell", "kind": "put", "premium": 50.0, "strike": 56200.0}]


@pytest.fixture()
def mclient(client, monkeypatch):  # noqa: F811
    store = json.loads((config.DATA_DIR / "store.json").read_text())
    store["crash_days"] = {"BTC": [{"date": "2024-08-05", "move_pct": 15.7}, {"date": "2026-12-04", "move_pct": 20.9}], "ETH": []}
    (config.DATA_DIR / "store.json").write_text(json.dumps(store))
    monkeypatch.setattr(mine, "path_for_day", _fake_path)
    return client


def test_run_replays_biggest_day_first_and_signs_results(mclient):
    r = mclient.post("/api/mine/run", json={"spec": SPEC, "offset": 0, "count": 1}).json()
    assert r["total_days"] == 2 and r["next_offset"] == 1
    day = r["results"][0]
    assert day["date"] == "2026-12-04" and day["exit_pct"] == -34 and day["exit_reason"] == "stop loss" and day["proof"]
    assert mclient.post("/api/mine/run", json={"spec": {**SPEC, "leverage": 0}}).status_code == 422


def test_guard_on_own_strategy_blocks_then_places_resized(mclient, monkeypatch):
    res = mclient.post("/api/mine/run", json={"spec": SPEC, "count": 2}).json()["results"]
    r = mclient.post("/api/mine/copy", json={"spec": SPEC, "amount": 500, "limit_pct": 17, "results": res}).json()
    assert r["decision"]["action"] == "pause" and r["action"]["action"] == "blocked" and r["orders"] == []
    assert r["decision"]["fraction"] == pytest.approx(0.5)

    placed = []

    class FakeClient:
        base = "x"

        def place_limit(self, symbol, side, size, price, post_only=True, client_order_id=None):
            placed.append((symbol, side, size, client_order_id))
            return {"id": len(placed), "state": "open"}

        def sweep_demo_orders(self, max_age_s=60):
            return []

    monkeypatch.setattr(delta_trading.TestnetClient, "from_env", classmethod(lambda cls: FakeClient()))
    monkeypatch.setattr(delta_trading, "option_chain", lambda und, base=None: _chain())
    monkeypatch.setattr(mine, "today", lambda spec, chain, amount, fraction=1.0: mine.__dict__["_real_today"](
        spec, chain, amount, fraction, now=datetime(2026, 12, 17, 6, tzinfo=timezone.utc)))
    r = mclient.post("/api/mine/copy", json={"spec": SPEC, "amount": 500, "limit_pct": 17, "results": res, "fraction": 0.5}).json()
    assert r["action"]["action"] == "2 testnet orders placed"
    assert [(s, side, n) for s, side, n, _ in placed] == [("P-BTC-56200-171226", "sell", 43), ("C-BTC-59800-171226", "sell", 43)]
    assert all(cid.startswith("xray-mine-") for *_, cid in placed)  # swept like every other demo order


mine._real_today = mine.today


def test_tampered_results_are_refused(mclient):
    res = mclient.post("/api/mine/run", json={"spec": SPEC, "count": 2}).json()["results"]
    forged = [{**x, "exit_pct": 5} for x in res]
    assert mclient.post("/api/mine/copy", json={"spec": SPEC, "amount": 500, "limit_pct": 20, "results": forged}).status_code == 422
    other = {**SPEC, "leverage": 1}  # results of one strategy cannot clear a different one
    assert mclient.post("/api/mine/copy", json={"spec": other, "amount": 500, "limit_pct": 20, "results": res}).status_code == 422


def test_saved_strategies_prefs_and_history_belong_to_the_user(mclient):
    assert mclient.get("/api/mine").status_code == 401
    mclient.post("/api/account/signup", json={"email": "a@b.co", "password": "longpassword"})
    s = mclient.post("/api/mine", json={"spec": SPEC, "summary": {"days": 2, "worst_exit_pct": -34, "worst_date": "2026-12-04"}}).json()["strategy"]
    assert s["name"] == "Strangle" and s["summary"]["worst_exit_pct"] == -34
    s2 = mclient.post("/api/mine", json={"spec": {**SPEC, "leverage": 5}, "id": s["id"]}).json()["strategy"]
    assert s2["id"] == s["id"] and s2["spec"]["leverage"] == 5
    assert len(mclient.get("/api/mine").json()["strategies"]) == 1

    assert mclient.post("/api/prefs", json={"limit_pct": 12, "amount": 750}).status_code == 200
    assert mclient.get("/api/prefs").json()["prefs"] == {"limit_pct": 12, "amount": 750}

    res = mclient.post("/api/mine/run", json={"spec": SPEC, "count": 2}).json()["results"]
    mclient.post("/api/mine/copy", json={"spec": SPEC, "amount": 500, "limit_pct": 17, "results": res})
    mine_hist = mclient.get("/api/actions").json()
    assert mine_hist and mine_hist[0]["action"] == "blocked"

    mclient.post("/api/account/logout")
    mclient.cookies.clear()
    assert mclient.get("/api/actions").json() == []  # signed out: someone else's history is not shown
    mclient.post("/api/account/login", json={"email": "a@b.co", "password": "longpassword"})
    mclient.delete(f"/api/mine/{s['id']}")
    assert mclient.get("/api/mine").json()["strategies"] == []
