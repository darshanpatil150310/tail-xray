from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from xray.exit_model import FEATURES, ExitModel, features_from_path, rows_for_trade, train
from xray.profile import template_from_trades
from xray.trades import Leg, Trade

UTC = timezone.utc


def _path(n=60, spot0=70000.0, drift=-20.0, premium_pct=2.0, loss_per_min=0.1):
    t0 = int(datetime(2026, 2, 5, 10, tzinfo=UTC).timestamp())
    p = pd.DataFrame({
        "time": t0 + 60 * np.arange(n),
        "spot": spot0 + drift * np.arange(n),
        "pnl_pct": -loss_per_min * np.arange(n),
    })
    p.attrs.update(spot0=spot0, premium_pct=premium_pct, put_strike=69800.0, call_strike=70200.0,
                   expiry=t0 + 120 * 60)
    return p


def _trade(day: date, exit_min: int, early=True, put_k=69720.0, call_k=70280.0, contracts=500.0):
    entry = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
    exp = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    legs = [
        Leg("P", "put", "BTC", put_k, exp, "sell", contracts, 0.001, 200, 100),
        Leg("C", "call", "BTC", call_k, exp, "sell", contracts, 0.001, 200, 100),
    ]
    return Trade(9, day.toordinal(), entry, entry + timedelta(minutes=exit_min), legs, 1.0, early, fees_usd=5.0)


def test_features_values():
    f = features_from_path(_path())
    assert list(f.columns) == FEATURES
    row = f.iloc[10]
    assert row.pnl_pct == pytest.approx(-1.0)
    assert row.loss_x_premium == pytest.approx(0.5)  # 1% loss / 2% premium
    assert row.minutes_held == 10
    assert row.minutes_to_expiry == 110
    assert row.spot_move_pct == pytest.approx(100 * (-200) / 70000)
    # spot 69800 sits exactly on the put strike
    assert row.dist_nearest_strike_pct == pytest.approx(0.0, abs=1e-9)


def test_rows_label_only_real_exit_minute():
    tr = _trade(date(2026, 1, 2), exit_min=30)
    rows = rows_for_trade(tr, _path())
    assert rows.closes_now.sum() == 1
    assert rows.closes_now.iloc[30] == 1
    assert len(rows) == 31  # nothing after the exit


def test_rows_expiry_trade_has_no_positive():
    tr = _trade(date(2026, 1, 2), exit_min=120, early=False)
    rows = rows_for_trade(tr, _path(n=121))
    assert rows.closes_now.sum() == 0 and len(rows) == 121


def _synthetic_rows(n_trades=60):
    """Trades that close exactly when the loss reaches 2x premium."""
    frames = []
    for i in range(n_trades):
        p = _path(n=100, loss_per_min=0.05 + 0.01 * (i % 5))
        loss_x = -p.pnl_pct / 2.0
        exit_min = int(np.argmax(loss_x.values > 2.0)) if (loss_x > 2.0).any() else 99
        tr = _trade(date(2025, 1, 1) + timedelta(days=i), exit_min=exit_min, early=exit_min < 99)
        frames.append(rows_for_trade(tr, p))
    return pd.concat(frames, ignore_index=True)


def test_model_prefers_exit_at_big_loss():
    m = train(_synthetic_rows())
    probe = pd.DataFrame([
        {"pnl_pct": -6.0, "loss_x_premium": 3.0, "minutes_held": 50, "minutes_to_expiry": 70,
         "spot_move_pct": -1.4, "dist_nearest_strike_pct": -1.0},
        {"pnl_pct": -1.0, "loss_x_premium": 0.5, "minutes_held": 50, "minutes_to_expiry": 70,
         "spot_move_pct": -1.4, "dist_nearest_strike_pct": -1.0},
    ])[FEATURES]
    hz = m.hazard(probe)
    assert hz[0] > hz[1]


def test_exit_distribution_sums_le_1():
    m = train(_synthetic_rows())
    dist = m.exit_distribution(_path(n=100, loss_per_min=0.08))
    assert len(dist) == 100
    assert (dist >= 0).all() and dist.sum() <= 1.0 + 1e-9


def test_excluded_day_not_in_training():
    rows = _synthetic_rows(10)
    day = rows.day.iloc[0]
    m = train(rows, exclude_dates={day})
    assert m.n_rows == int((rows.day != day).sum())


def test_no_positive_labels_gives_zero_hazard():
    tr = _trade(date(2026, 1, 2), exit_min=120, early=False)
    m = train(rows_for_trade(tr, _path(n=121)))
    assert m.exit_distribution(_path(n=50)).sum() == 0.0


def test_template_follows_dominant_recent_schedule():
    """A strategy that moved from 04:00 same-day to 18:00 overnight entries must not get a median 11:00 entry."""
    same_day = [_trade(date(2026, 9, 1) + timedelta(days=i), 30) for i in range(8)]
    for t in same_day:
        t.entry = t.entry.replace(hour=4)
    overnight = []
    for i in range(12):
        t = _trade(date(2026, 10, 1) + timedelta(days=i), 30, contracts=900.0)
        t.entry = t.entry.replace(hour=18) - timedelta(days=1)
        overnight.append(t)
    t = template_from_trades(same_day + overnight, spot_fn=lambda und, ts: 70000.0)
    assert t.entry_minute_utc == 18 * 60 and t.entry_day_offset == -1
    assert t.size_mult == pytest.approx(900 * 0.001 * 70000 / 1000)


def test_template_uses_last_20():
    old = [_trade(date(2025, 1, 1) + timedelta(days=i), 30, put_k=63000.0, call_k=77000.0) for i in range(30)]
    new = [_trade(date(2025, 3, 1) + timedelta(days=i), 30, put_k=69720.0, call_k=70280.0) for i in range(20)]
    t = template_from_trades(old + new, spot_fn=lambda und, ts: 70000.0)
    assert t.put_dist_pct == pytest.approx(-0.4)
    assert t.call_dist_pct == pytest.approx(0.4)
    assert t.size_mult == pytest.approx(500 * 0.001 * 70000 / 1000)  # 35x
    assert t.entry_minute_utc == 600 and t.entry_day_offset == 0
    assert t.fee_pct == pytest.approx(0.5)
