"""Position template: today's typical position, from the strategy's last 20 strangle trades."""
from __future__ import annotations

from statistics import median
from typing import Callable

from . import config, delta_public
from .replay import CAPITAL_USD, Template
from .trades import Trade


def spot_at(underlying: str, ts: int) -> float:
    """Delta spot index at the start of the minute containing ts."""
    m = ts - ts % 60
    df = delta_public.candles(config.SPOT_INDEX[underlying], "1m", m, m + 60)
    if df.empty:
        raise ValueError(f"no spot for {underlying} at {ts}")
    return float(df.open.iloc[0])


def strangle_legs(t: Trade):
    puts = [l for l in t.legs if l.kind == "put" and l.side == "sell"]
    calls = [l for l in t.legs if l.kind == "call" and l.side == "sell"]
    if len(puts) == 1 and len(calls) == 1 and len(t.legs) == 2:
        return puts[0], calls[0]
    return None


def template_from_trades(trades: list[Trade], spot_fn: Callable[[str, int], float] = spot_at,
                         last_n: int = config.TEMPLATE_LAST_N) -> Template:
    st = [t for t in sorted(trades, key=lambda t: t.entry) if strangle_legs(t)]
    if not st:
        raise ValueError("no short-strangle trades")
    recent = st[-last_n:]
    put_d, call_d, size, minute, offset, fee = [], [], [], [], [], []
    for t in recent:
        p, c = strangle_legs(t)
        s0 = spot_fn(p.underlying, int(t.entry.timestamp()))
        put_d.append(100.0 * (p.strike / s0 - 1.0))
        call_d.append(100.0 * (c.strike / s0 - 1.0))
        size.append(p.size * p.contract_value * s0 / CAPITAL_USD)
        minute.append(t.entry.hour * 60 + t.entry.minute)
        offset.append((t.entry.date() - p.expiry.date()).days)
        fee.append(100.0 * t.fees_usd / CAPITAL_USD)
    return Template(
        underlying=recent[-1].legs[0].underlying,
        entry_minute_utc=int(median(minute)),
        entry_day_offset=max(set(offset), key=offset.count),
        put_dist_pct=float(median(put_d)),
        call_dist_pct=float(median(call_d)),
        size_mult=float(median(size)),
        fee_pct=float(median(fee)),
    )
