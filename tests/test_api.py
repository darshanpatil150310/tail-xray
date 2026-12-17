import json
import pickle
from datetime import datetime, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from xray import config, delta_public, delta_trading
from xray.exit_model import ExitModel

T0 = int(datetime(2024, 8, 5, 10, tzinfo=timezone.utc).timestamp())
SENT: list[str] = []  # Telegram alerts captured instead of sent
CHATS: list = []  # which chat each captured alert was addressed to (None = the server's default chat)


def _strategy(sid, bad, aum=100000.0, enough=True):
    day = {"date": "2024-08-05", "crash_date": "2024-08-05", "move_pct": 15.7, "likely_pct": bad / 2, "bad_pct": bad,
           "likely_exit": datetime.fromtimestamp(T0 + 120, timezone.utc).isoformat(),
           "bad_exit": datetime.fromtimestamp(T0 + 180, timezone.utc).isoformat(),
           "entry": datetime.fromtimestamp(T0, timezone.utc).isoformat(),
           "expiry": datetime.fromtimestamp(T0 + 240, timezone.utc).isoformat(),
           "put_symbol": "P-BTC-57800-050824", "call_symbol": "C-BTC-58200-050824", "spot0": 58000.0,
           "premium_pct": 3.0, "min_pnl_pct": bad}
    return {
        "meta": {"id": sid, "name": f"S{sid}", "leverage": 25.0, "is_options": True, "underlying": "BTC",
                 "allocated_usd": aum, "traders": 10, "card_return_pct": 5.0, "card_drawdown_pct": 3.0, "n_trades": 100},
        "template": {"underlying": "BTC", "entry_minute_utc": 600, "entry_day_offset": 0, "put_dist_pct": -0.4,
                     "call_dist_pct": 0.4, "size_mult": 12.5, "fee_pct": 0.5},
        "enough_data": enough, "n_trades_learned": 100, "trades_per_day": 1.0,
        "days": [day], "days_tested": 1, "days_skipped": 0, "worst": day,
        "worst_real_check": {}, "out_of_sample": {},
    }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "models").mkdir()
    (tmp_path / "paths").mkdir()
    store = {"built_at": "2026-12-15T00:00:00+00:00", "strategies": {"1": _strategy(1, -63.7), "2": _strategy(2, -10.0)}}
    (tmp_path / "store.json").write_text(json.dumps(store))
    for sid in (1, 2):
        (tmp_path / "models" / f"{sid}.pkl").write_bytes(pickle.dumps(ExitModel(None, 0, 0)))
        bad = store["strategies"][str(sid)]["worst"]["bad_pct"]
        pd.DataFrame({"time": [T0 + 60 * i for i in range(5)], "spot": [58000, 57500, 57000, 56500, 56000],
                      "pnl_pct": [0, -5, -25, bad, bad / 2], "pnl_worst_pct": [0, -6, -30, bad, bad / 2],
                      "put_mark": [100, 200, 500, 900, 1000], "call_mark": [100, 50, 20, 5, 1]}
                     ).to_csv(tmp_path / "paths" / f"{sid}_2024-08-05.csv", index=False)

    def offline(*a, **k):
        raise ConnectionError("Delta unreachable")

    monkeypatch.setattr(delta_public, "list_strategies", offline)
    from xray import notify

    SENT.clear()
    monkeypatch.setattr(notify, "send", lambda text, timeout=4.0, chat=None: SENT.append((chat, text)[1]) or CHATS.append(chat) or True)
    CHATS.clear()
    from xray import accounts

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    monkeypatch.setattr(accounts, "bot_username", lambda: "test_bot")
    monkeypatch.setattr(accounts, "_url", lambda: None)
    monkeypatch.setattr(notify, "_env", lambda: (None, None))  # never reach the real bot from tests
    accounts._last_check[0] = 0.0
    from app import main

    main._cache.clear()
    main.ACTIONS.clear()
    return TestClient(main.app)


def test_cards_flip_with_limit_and_fall_back_to_cache(client):
    r = client.get("/api/strategies", params={"limit_pct": 20}).json()
    assert r["live"] is False and r["as_of"] == "2026-12-15T00:00:00+00:00"
    status = {c["id"]: c["status"] for c in r["cards"]}
    assert status == {1: "red", 2: "green"}
    r = client.get("/api/strategies", params={"limit_pct": 70}).json()
    assert {c["id"]: c["status"] for c in r["cards"]} == {1: "green", 2: "green"}


def test_bad_inputs_return_422_with_message(client):
    r = client.get("/api/strategies", params={"amount": -5})
    assert r.status_code == 422 and "Amount" in r.json()["detail"]
    r = client.post("/api/copy", json={"strategy_id": 1, "amount": 0, "limit_pct": 20})
    assert r.status_code == 422


def test_replay_changes_with_size_and_limit(client):
    a = client.get("/api/strategies/1/replay", params={"limit_pct": 20}).json()
    b = client.get("/api/strategies/1/replay", params={"limit_pct": 20, "size_frac": 0.3}).json()
    assert a["day"]["bad_pct"] < b["day"]["bad_pct"]
    assert a["breach_time"] is not None
    assert any("limit" in s for s in a["story"])
    c = client.get("/api/strategies/1/replay", params={"limit_pct": 90}).json()
    assert c["breach_time"] is None


def test_paused_copy_without_fraction_sends_no_order(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must not place orders")

    monkeypatch.setattr(delta_trading.TestnetClient, "from_env", classmethod(lambda cls: boom()))
    r = client.post("/api/copy", json={"strategy_id": 1, "amount": 500, "limit_pct": 20}).json()
    assert r["decision"]["action"] == "pause" and r["orders"] == []
    assert r["action"]["action"] == "blocked"
    assert client.get("/api/actions").json()[0]["action"] == "blocked"


class FakeClient:
    base = "fake"
    placed = []

    def place_limit(self, symbol, side, size, price, post_only=True, client_order_id=None):
        FakeClient.placed.append((symbol, side, size, price))
        return {"id": len(FakeClient.placed), "state": "open", "product_id": 1}

    def cancel(self, *a):
        return {}


def test_resized_copy_places_two_testnet_orders(client, monkeypatch):
    FakeClient.placed = []
    monkeypatch.setattr(delta_trading.TestnetClient, "from_env", classmethod(lambda cls: FakeClient()))
    chain = [{"symbol": f"{cp}-BTC-{k}-311299", "strike_price": str(k), "contract_type": t, "mark_price": "100",
              "tick_size": "0.1", "contract_value": "0.001", "product_id": k, "spot_price": "46300"}
             for k in range(45000, 48001, 200) for cp, t in (("P", "put_options"), ("C", "call_options"))]
    monkeypatch.setattr(delta_trading, "option_chain", lambda und, base=None: chain)
    r = client.post("/api/copy", json={"strategy_id": 1, "amount": 500, "limit_pct": 20, "fraction": 0.3, "keep": True}).json()
    assert r["error"] is None and len(r["orders"]) == 2
    assert [p[1] for p in FakeClient.placed] == ["sell", "sell"]
    assert "2 testnet orders placed" in r["action"]["action"]


def test_order_error_is_shown_not_hidden(client, monkeypatch):
    def denied(cls):
        raise delta_trading.DeltaError(401, '{"error":{"code":"ip_not_whitelisted_for_api_key"}}')

    monkeypatch.setattr(delta_trading.TestnetClient, "from_env", classmethod(denied))
    r = client.post("/api/copy", json={"strategy_id": 1, "amount": 500, "limit_pct": 20, "fraction": 0.3}).json()
    assert "ip_not_whitelisted" in r["error"] and r["orders"] == []


def test_blocked_copy_records_all_five_fields_and_alerts(client):
    r = client.post("/api/copy", json={"strategy_id": 1, "amount": 500, "limit_pct": 20}).json()
    a = r["action"]
    for k in ("trader", "detected", "decision", "why", "action"):
        assert a[k] and a[k] != "-", k
    assert "$500" in a["trader"] and "20%" in a["trader"]
    assert len(SENT) == 1 and "Copy paused" in SENT[0] and "Why:" in SENT[0]


def test_alert_format_has_five_fields():
    from xray import notify

    text = notify.format_alert({"strategy": "S", "trader": "t", "detected": "d", "decision": "x", "why": "w",
                                "action": "2 testnet orders placed"})
    assert all(f"{k}:" in text for k in ("Trader", "Detected", "Decision", "Why", "Action"))


def test_value_endpoint(client):
    v = client.get("/api/value", params={"limit_pct": 20, "amount": 500}).json()
    assert v["capital_over_limit_usd"] == 100000.0 and v["strategies_paused"] == 1


# ---------------------------------------------------------------- accounts + Telegram linking
def _signup(client, email="riya@example.com", pw="longpassword"):
    return client.post("/api/account/signup", json={"email": email, "password": pw})


def test_signup_login_logout(client):
    r = _signup(client)
    assert r.status_code == 200 and r.json()["user"]["email"] == "riya@example.com"
    assert client.get("/api/account").json()["user"]["email"] == "riya@example.com"
    assert _signup(client).status_code == 409  # same email twice
    client.post("/api/account/logout")
    assert client.get("/api/account").json()["user"] is None
    assert client.post("/api/account/login", json={"email": "riya@example.com", "password": "wrongpass1"}).status_code == 401
    assert client.post("/api/account/login", json={"email": "RIYA@example.com", "password": "longpassword"}).status_code == 200


def test_signup_rejects_bad_input(client):
    assert _signup(client, email="not-an-email").status_code == 422
    assert _signup(client, pw="short").status_code == 422


def test_password_is_hashed_and_session_is_signed():
    from xray import accounts

    h = accounts.hash_password("longpassword")
    assert "longpassword" not in h and accounts.check_password("longpassword", h) and not accounts.check_password("nope", h)
    tok = accounts.make_session(7)
    assert accounts.read_session(tok) == 7
    assert accounts.read_session(tok[:-1] + ("0" if tok[-1] != "0" else "1")) is None  # tampered
    assert accounts.read_session(accounts.make_session(7, now=0)) is None  # expired


def test_telegram_link_routes_alerts_to_the_users_chat(client, monkeypatch):
    from xray import accounts

    _signup(client)
    link = client.post("/api/account/telegram/start").json()
    assert link["url"] == f"https://t.me/test_bot?start={link['code']}"

    class Resp:
        def __init__(self, data): self.data = data
        def json(self): return self.data

    updates = {"ok": True, "result": [{"update_id": 5, "message": {"text": f"/start {link['code']}",
                                                                    "chat": {"id": 4242, "username": "riya"}}}]}
    monkeypatch.setattr(accounts.notify, "_env", lambda: ("tok", None))
    monkeypatch.setattr(accounts.httpx, "get", lambda *a, **k: Resp(updates))
    user = client.post("/api/account/telegram/check").json()["user"]
    assert user["telegram"] and user["telegram_name"] == "riya"
    assert client.get("/api/alerts").json()["personal"] is True

    CHATS.clear()
    client.post("/api/copy", json={"strategy_id": 1, "amount": 500, "limit_pct": 15})
    assert CHATS and CHATS[-1] == "4242"  # the guard alert went to this user's own chat


def test_account_routes_need_login(client):
    assert client.post("/api/account/telegram/start").status_code == 401


def test_disconnect_command_unlinks_the_chat(client, monkeypatch):
    from xray import accounts

    _signup(client)
    code = client.post("/api/account/telegram/start").json()["code"]

    class Resp:
        def __init__(self, data): self.data = data
        def json(self): return self.data

    feed = {"ok": True, "result": [{"update_id": 1, "message": {"text": code, "chat": {"id": 99, "first_name": "R"}}}]}
    monkeypatch.setattr(accounts.notify, "_env", lambda: ("tok", None))
    monkeypatch.setattr(accounts.httpx, "get", lambda *a, **k: Resp(feed))
    assert client.post("/api/account/telegram/check").json()["user"]["telegram"]  # a bare code also links

    feed["result"] = [{"update_id": 2, "message": {"text": "/disconnect", "chat": {"id": 99}}}]
    accounts.check_telegram_links()
    assert client.get("/api/account").json()["user"]["telegram"] is False
    assert any("Disconnected" in s for s in SENT)
