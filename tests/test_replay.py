from datetime import date, datetime, timezone

import pandas as pd
import pytest

from xray.options import option_symbol, parse_symbol
from xray.replay import CAPITAL_USD, Template, path_from_marks, replay_legs, replay_path

T0 = int(datetime(2026, 2, 5, 10, tzinfo=timezone.utc).timestamp())


def _df(values, start=T0):
    return pd.DataFrame(
        [{"time": start + 60 * i, "open": v, "high": v * 1.1, "low": v * 0.9, "close": v} for i, v in enumerate(values)]
    )


def test_symbol_roundtrip():
    s = "P-BTC-71400-050226"
    kind, und, strike, exp = parse_symbol(s)
    assert option_symbol(kind, und, strike, exp.date()) == s


def test_path_short_strangle_pnl():
    spot = _df([70000, 69000, 68000])
    put = _df([200, 400, 900])
    call = _df([150, 80, 10])
    p = path_from_marks(spot, put, call, T0, T0 + 120, size_mult=10.0, fee_pct=0.0)
    # pnl% = 100 * size_mult / spot0 * sum(premium - mark)
    assert p.pnl_pct.iloc[0] == pytest.approx(0.0)
    assert p.pnl_pct.iloc[2] == pytest.approx(100 * 10 / 70000 * ((200 - 900) + (150 - 10)))
    # worst-price column uses candle highs (buying back a short at the high)
    assert p.pnl_worst_pct.iloc[2] < p.pnl_pct.iloc[2]
    assert p.attrs["premium_pct"] == pytest.approx(100 * 10 / 70000 * 350)


def test_pnl_scales_with_size():
    spot, put, call = _df([70000, 69000]), _df([200, 600]), _df([150, 50])
    a = path_from_marks(spot, put, call, T0, T0 + 60, 5.0, 0.0)
    b = path_from_marks(spot, put, call, T0, T0 + 60, 10.0, 0.0)
    assert b.pnl_pct.iloc[-1] == pytest.approx(2 * a.pnl_pct.iloc[-1])


def test_forward_fills_sparse_marks():
    spot = _df([70000, 69500, 69000, 68500])
    put = _df([200, 500]).iloc[[0]]  # only first minute present
    call = _df([150, 100, 90, 80])
    p = path_from_marks(spot, put, call, T0, T0 + 180, 10.0, 0.0)
    assert len(p) == 4 and p.put_mark.isna().sum() == 0


def test_loss_capped_at_minus_100():
    spot, put, call = _df([70000, 50000]), _df([100, 30000]), _df([100, 0])
    p = path_from_marks(spot, put, call, T0, T0 + 60, 25.0, 0.0)
    assert p.pnl_pct.min() == -100.0 and p.pnl_worst_pct.min() == -100.0


@pytest.mark.network
def test_replay_real_5feb():
    # The real trade: sold P-71400 / C-71800 at 10:00 UTC, 698 contracts x 0.001 BTC; bought back 11:23 UTC
    p = replay_legs(
        "BTC",
        "P-BTC-71400-050226",
        "C-BTC-71800-050226",
        entry=datetime(2026, 2, 5, 10, 0, tzinfo=timezone.utc),
        expiry=datetime(2026, 2, 5, 12, 0, tzinfo=timezone.utc),
        contracts=698,
        contract_value=0.001,
        fee_usd=17.31,
    )
    at_exit = p[p.time == int(datetime(2026, 2, 5, 11, 23, tzinfo=timezone.utc).timestamp())].pnl_pct.iloc[0]
    assert at_exit == pytest.approx(-44.42, abs=3.0)


@pytest.mark.network
def test_replay_template_picks_listed_strikes():
    t = Template("BTC", entry_minute_utc=600, entry_day_offset=0, put_dist_pct=-0.4, call_dist_pct=0.4,
                 size_mult=12.5, fee_pct=0.5)
    p = replay_path(t, date(2024, 8, 5))
    assert p.attrs["put_symbol"].startswith("P-BTC-") and p.attrs["call_symbol"].startswith("C-BTC-")
    assert p.time.iloc[-1] == int(datetime(2024, 8, 5, 12, tzinfo=timezone.utc).timestamp())
    assert p.pnl_pct.iloc[-1] < 0  # 5 Aug 2024 crash hurts a short strangle
