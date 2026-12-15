"""Crash days: UTC days where high or low moved >= threshold from the open."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from . import config, delta_public


@dataclass(frozen=True)
class CrashDay:
    underlying: str
    date: date
    move_pct: float  # fraction, e.g. 0.149


def find_crash_days(daily: pd.DataFrame, underlying: str, threshold: float = config.CRASH_THRESHOLD) -> list[CrashDay]:
    out = []
    for r in daily.itertuples(index=False):
        if r.open <= 0:
            continue
        move = round(max(r.high - r.open, r.open - r.low) / r.open, 6)
        if move >= threshold:
            out.append(CrashDay(underlying, datetime.fromtimestamp(r.time, timezone.utc).date(), move))
    return out


def load_crash_days(underlying: str) -> list[CrashDay]:
    """Crash days for BTC/ETH between CRASH_START and CRASH_END from Delta's spot index."""
    def ts(d: date) -> int:
        return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())

    df = delta_public.candles(config.SPOT_INDEX[underlying], "1d", ts(config.CRASH_START), ts(config.CRASH_END) + 86400)
    return find_crash_days(df, underlying)


def replay_days(crash_days: list[CrashDay], overnight: bool) -> list[tuple[date, CrashDay]]:
    """Expiry days to replay, each once, sorted. An overnight strategy (entered the evening before expiry) is
    replayed on the crash day and the morning after; when two crashes land on the same expiry day, the crash
    on that day itself is the one reported."""
    chosen: dict[date, CrashDay] = {}
    for cd in crash_days:
        for exp in [cd.date] + ([cd.date + timedelta(days=1)] if overnight else []):
            if exp not in chosen or cd.date == exp:
                chosen[exp] = cd
    return sorted(chosen.items())
