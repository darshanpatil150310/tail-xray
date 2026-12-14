import numpy as np
import pandas as pd
import pytest

from xray.scorer import fit_stats, score_arrays


def test_no_exits_means_held_to_expiry():
    pnl = np.array([0, -5, -20, -10.0])
    r = score_arrays(np.zeros(4), pnl, pnl - 1)
    assert r.likely_pct == -10 and r.likely_idx == 3
    assert r.bad_pct == -10 and r.bad_idx == 3


def test_likely_is_median_exit_and_bad_fills_one_minute_late_at_worst():
    pnl = np.array([0, -2, -4, -30, -30, -6.0])
    worst = np.array([0, -3, -5, -35, -40, -6.0])
    dist = np.array([0, 0.2, 0.6, 0.15, 0, 0])  # cum: 0, .2, .8, .95
    r = score_arrays(dist, pnl, worst)
    assert r.likely_idx == 2 and r.likely_pct == -4
    # 5-95% window = minutes 1..3; filled a minute late at the worst price -> worst[2..4] -> -40 at minute 4
    assert r.bad_pct == -40 and r.bad_idx == 4


def test_bad_never_better_than_likely_and_capped():
    pnl = np.array([0, -150, 10.0])
    r = score_arrays(np.array([0, 0, 0.0]), np.maximum(pnl, -100), pnl)
    assert r.bad_pct <= r.likely_pct
    assert r.bad_pct >= -100


def test_fit_stats():
    df = pd.DataFrame({"real": [-1, 2, -10, 4.0], "likely": [-1.5, 2, -8, 3.5], "bad": [-3, 1, -12, 2.0]})
    corr, share = fit_stats(df.real, df.likely, df.bad)
    assert corr == pytest.approx(np.corrcoef(df.real, df.likely)[0, 1])
    assert share == 1.0
