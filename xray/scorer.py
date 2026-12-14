"""Turn the exit model's exit distribution into a likely and a bad-case result.

Likely   = P&L at the median exit (exit distribution, with 'held to expiry' as the final outcome).
Bad case = the worse of (a) the worst exit in the 5-95% exit window, filled one minute late at that
           minute's worst option price (candle high for a short), and (b) no exit: held to expiry.
           Never better than likely. Losses capped at -100% of capital.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .exit_model import FEATURES, ExitModel


@dataclass
class Score:
    likely_pct: float
    likely_idx: int
    bad_pct: float
    bad_idx: int


def score_arrays(dist: np.ndarray, pnl: np.ndarray, pnl_worst: np.ndarray) -> Score:
    n = len(pnl)
    last = n - 1
    cum = np.cumsum(dist)

    def first(q: float) -> int:
        hit = np.nonzero(cum >= q - 1e-12)[0]
        return int(hit[0]) if len(hit) else last

    li = first(0.5)
    likely = float(pnl[li])
    cands = [(likely, li), (float(pnl[last]), last)]
    if len(cum) and cum[-1] >= 0.05:
        for t in range(first(0.05), first(0.95) + 1):
            j = min(t + 1, last)
            cands.append((float(pnl_worst[j]), j))
    bad, bi = min(cands, key=lambda c: c[0])
    return Score(max(likely, -100.0), li, max(bad, -100.0), bi)


def score_path(model: ExitModel, features: pd.DataFrame, pnl_worst) -> Score:
    h = model.hazard(features[FEATURES])
    dist = np.concatenate([[1.0], np.cumprod(1.0 - h)[:-1]]) * h
    return score_arrays(dist, features.pnl_pct.to_numpy(dtype=float), np.asarray(pnl_worst, dtype=float))


def score_trades(model: ExitModel, paths: pd.DataFrame) -> pd.DataFrame:
    """Likely / bad case for each real trade, replayed on its own real legs (paths from fetch_training)."""
    out = []
    for tid, g in paths.groupby("trade_id", sort=False):
        s = score_path(model, g, g.pnl_worst_pct)
        out.append({"trade_id": tid, "likely": s.likely_pct, "bad": s.bad_pct})
    return pd.DataFrame(out)


def fit_stats(real, likely, bad, tol: float = 1.0) -> tuple[float, float]:
    """(correlation of likely replay vs real P&L, share of real trades no worse than the bad case within tol pts)."""
    real, likely, bad = (np.asarray(x, dtype=float) for x in (real, likely, bad))
    corr = float(np.corrcoef(real, likely)[0, 1]) if len(real) > 2 else float("nan")
    share = float(np.mean(real >= bad - tol)) if len(real) else float("nan")
    return corr, share
