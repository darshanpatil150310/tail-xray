import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from xray.crashdays import find_crash_days

FIX = Path(__file__).parent / "fixtures"


def _frame(rows):
    t0 = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
    return pd.DataFrame(
        [{"time": t0 + i * 86400, "open": o, "high": h, "low": l, "close": c} for i, (o, h, l, c) in enumerate(rows)]
    )


def test_threshold_boundary():
    days = find_crash_days(_frame([(100, 109, 95, 100), (100, 107.9, 92.1, 100)]), "BTC")
    assert [d.date for d in days] == [date(2025, 1, 1)]
    assert days[0].move_pct == 0.09
    assert days[0].underlying == "BTC"


def test_up_move_counts():
    days = find_crash_days(_frame([(100, 122, 99, 120)]), "ETH")
    assert len(days) == 1 and round(days[0].move_pct, 2) == 0.22


def test_real_btc_5_aug_2024():
    df = pd.DataFrame(json.loads((FIX / "btcusd_1d_2024.json").read_text()))
    days = {d.date: d for d in find_crash_days(df, "BTC")}
    assert date(2024, 8, 5) in days
    assert days[date(2024, 8, 5)].move_pct >= 0.15
