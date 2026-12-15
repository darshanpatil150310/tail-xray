from datetime import datetime, timezone

import pandas as pd

from xray.explain import explain

T0 = int(datetime(2026, 2, 5, 10, tzinfo=timezone.utc).timestamp())


def _path(pnls, spots, puts):
    n = len(pnls)
    return pd.DataFrame({"time": [T0 + 60 * i for i in range(n)], "spot": spots, "pnl_pct": pnls,
                         "pnl_worst_pct": [p - 1 for p in pnls], "put_mark": puts, "call_mark": [200] * n})


DAY = {"date": "2026-02-05", "put_symbol": "P-BTC-71400-050226", "call_symbol": "C-BTC-71800-050226",
       "premium_pct": 3.1, "likely_pct": -21.6, "bad_pct": -41.3,
       "likely_exit": datetime.fromtimestamp(T0 + 120, timezone.utc).isoformat(),
       "bad_exit": datetime.fromtimestamp(T0 + 180, timezone.utc).isoformat(),
       "expiry": "2026-02-05T12:00:00+00:00", "underlying": "BTC"}


def test_story_mentions_strikes_breach_and_buyback():
    p = _path([0, -5, -22, -45], [71600, 71500, 71300, 70300], [240, 400, 600, 1056])
    s = " ".join(explain("BTC Intraday Option Scalper", DAY, p, limit_pct=20))
    assert "71,400" in s and "71,800" in s
    assert "15:32 IST" in s  # breach minute: 10:02 UTC
    assert "4.4×" in s  # put bought back at 1056 vs 240 sold
    assert "fell through the 71,400 put strike" in s
    assert "-21.6%" in s and "-41.3%" in s


def test_story_when_limit_never_breached():
    p = _path([0, -1, -2, -3], [71600] * 4, [240] * 4)
    s = " ".join(explain("X", DAY | {"likely_pct": -2.0, "bad_pct": -3.0}, p, limit_pct=20))
    assert "stays inside your 20% limit" in s


def test_story_mentions_both_crossings_in_order():
    p = _path([0, -1, -3, -30], [71600, 71900, 71600, 71000], [240, 150, 240, 900])
    s = " ".join(explain("X", DAY, p, limit_pct=20))
    assert s.index("rose through the 71,800 call strike") < s.index("swung the other way: BTC fell through the 71,400 put strike")
