import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from xray.options import parse_symbol
from xray.trades import parse_meta, parse_trades

FIX = Path(__file__).parent / "fixtures"
OPTION_IDS = {9, 16, 17, 18, 27}


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def trades_of(sid):
    return parse_trades(load(f"trades_{sid}.json")["result"], sid)


def test_parse_symbol_put():
    leg = parse_symbol("P-BTC-71400-050226")
    assert leg == ("put", "BTC", 71400.0, datetime(2026, 2, 5, 12, tzinfo=timezone.utc))


def test_parse_symbol_future():
    assert parse_symbol("XRPUSD") == ("future", "XRP", None, None)


def test_scalper_5feb_loss():
    t5 = [t for t in trades_of(9) if t.entry.date() == date(2026, 2, 5)]
    assert len(t5) == 1
    t = t5[0]
    assert t.pnl_pct == pytest.approx(-44.42, abs=0.005)
    put = next(l for l in t.legs if l.symbol == "P-BTC-71400-050226")
    assert put.side == "sell"
    assert put.kind == "put" and put.strike == 71400
    assert t.exit == datetime(2026, 2, 5, 11, 23, 7, tzinfo=timezone.utc).replace(microsecond=t.exit.microsecond)
    assert t.closed_before_expiry


def test_expiry_settlement_is_not_early_exit():
    # BTC Consistent Strangles trade 33: closed at 12:00:04 UTC on expiry day by settlement
    t = next(t for t in trades_of(16) if t.trade_id == 33)
    assert not t.closed_before_expiry


def test_profit_engine_early_exits():
    ts = trades_of(17)
    assert len(ts) >= 117
    assert sum(t.closed_before_expiry for t in ts) >= 94


def test_open_trade_skipped():
    meta = load("trades_27.json")["meta"]
    assert len(trades_of(27)) == meta["no_of_trades"]


def test_legs_carry_prices_and_contract_value():
    t = trades_of(9)[0]
    for leg in t.legs:
        assert leg.contract_value == pytest.approx(0.001)
        assert leg.entry_price > 0
        assert leg.exit_price >= 0
        assert leg.size > 0


def test_five_options_strategies():
    strategies = load("strategies.json")["result"]
    docs = {s["id"]: load(f"trades_{s['id']}.json") for s in strategies}
    metas = parse_meta(strategies, docs)
    assert len(metas) == 15
    assert {m.id for m in metas if m.is_options} == OPTION_IDS
    scalper = next(m for m in metas if m.id == 9)
    assert scalper.name == "BTC Intraday Option Scalper"
    assert scalper.leverage == 25
    assert scalper.underlying == "BTC"
    assert scalper.card_return_pct == pytest.approx(float(docs[9]["meta"]["roi"]))
    assert scalper.card_drawdown_pct == pytest.approx(float(docs[9]["meta"]["max_drawdown"]))
    assert scalper.n_trades == docs[9]["meta"]["no_of_trades"]
    assert scalper.allocated_usd > 0 and scalper.traders > 0
