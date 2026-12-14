"""Exit model: per-minute probability that the strategy closes its position now.

Learned per strategy from its own public trades: each real trade is replayed on Delta's 1-minute marks,
every minute it was open becomes a row, and the label is 1 only on the minute it really closed.
Gradient-boosted trees (xray.gbt, numpy-only; scikit-learn's DLLs are blocked on this laptop).
Classes are NOT rebalanced, so predicted probabilities stay usable as a hazard rate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from .gbt import GBTClassifier
from .trades import Trade

FEATURES = ["pnl_pct", "loss_x_premium", "minutes_held", "minutes_to_expiry", "spot_move_pct", "dist_nearest_strike_pct"]


def features_from_path(path: pd.DataFrame) -> pd.DataFrame:
    """Six minute-level inputs. Path needs columns time, spot, pnl_pct and attrs spot0, premium_pct,
    put_strike, call_strike, expiry (UTC seconds)."""
    a = path.attrs
    t0 = int(path.time.iloc[0])
    spot = path.spot.to_numpy(dtype=float)
    premium = max(float(a["premium_pct"]), 1e-9)
    return pd.DataFrame(
        {
            "pnl_pct": path.pnl_pct.to_numpy(dtype=float),
            "loss_x_premium": -path.pnl_pct.to_numpy(dtype=float) / premium,
            "minutes_held": (path.time.to_numpy() - t0) / 60.0,
            "minutes_to_expiry": (int(a["expiry"]) - path.time.to_numpy()) / 60.0,
            "spot_move_pct": 100.0 * (spot / float(a["spot0"]) - 1.0),
            "dist_nearest_strike_pct": 100.0 * np.minimum(spot - a["put_strike"], a["call_strike"] - spot) / spot,
        }
    )[FEATURES]


def trade_day(trade: Trade) -> date:
    """The day a trade 'belongs' to: its option expiry date (overnight trades enter the evening before)."""
    exps = [l.expiry for l in trade.legs if l.expiry is not None]
    return min(exps).date() if exps else trade.entry.date()


def rows_for_trade(trade: Trade, path: pd.DataFrame) -> pd.DataFrame:
    """Training rows for one real trade, from entry to its real exit (or expiry). Label closes_now."""
    f = features_from_path(path)
    entry_ts = int(trade.entry.timestamp())
    exit_idx = int((trade.exit.timestamp() - (entry_ts - entry_ts % 60)) // 60)
    if trade.closed_before_expiry and 0 <= exit_idx < len(f):
        f = f.iloc[: exit_idx + 1].copy()
        f["closes_now"] = 0
        f.iloc[-1, f.columns.get_loc("closes_now")] = 1
    else:
        f = f.copy()
        f["closes_now"] = 0
    f["day"] = trade_day(trade)
    f["trade_id"] = trade.trade_id
    return f.reset_index(drop=True)


@dataclass
class ExitModel:
    clf: GBTClassifier | None
    n_rows: int
    n_exits: int
    excluded: set = field(default_factory=set)

    def hazard(self, X: pd.DataFrame) -> np.ndarray:
        if self.clf is None:
            return np.zeros(len(X))
        return np.clip(self.clf.predict_proba(X[FEATURES].to_numpy(dtype=float))[:, 1], 0.0, 1.0)

    def close_prob(self, path: pd.DataFrame) -> np.ndarray:
        return self.hazard(features_from_path(path))

    def exit_distribution(self, path: pd.DataFrame) -> np.ndarray:
        """P(first exit at minute t). The remainder 1 - sum = held to expiry."""
        h = self.close_prob(path)
        survive_before = np.concatenate([[1.0], np.cumprod(1.0 - h)[:-1]])
        return survive_before * h


def train(rows: pd.DataFrame, exclude_dates: set[date] | frozenset = frozenset()) -> ExitModel:
    data = rows[~rows.day.isin(set(exclude_dates))] if len(exclude_dates) else rows
    n_exits = int(data.closes_now.sum())
    if n_exits == 0 or n_exits == len(data):
        return ExitModel(None, len(data), n_exits, set(exclude_dates))
    clf = GBTClassifier(n_iter=150, learning_rate=0.05, max_depth=3, min_samples_leaf=20)
    clf.fit(data[FEATURES].to_numpy(dtype=float), data.closes_now.to_numpy())
    return ExitModel(clf, len(data), n_exits, set(exclude_dates))
