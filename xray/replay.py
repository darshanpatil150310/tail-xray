"""Minute-by-minute replay of a short strangle on Delta's real 1-minute option marks.

P&L is % of strategy capital (Delta's marketplace records P&L on $1,000).
size_mult = notional per leg / capital = contracts * contract_value * spot_at_entry / 1000.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import config, delta_public
from .options import expiry_dt, option_symbol

CAPITAL_USD = 1000.0
MAX_STRIKE_TRIES = 10


class NoData(Exception):
    pass


@dataclass
class Template:
    underlying: str
    entry_minute_utc: int  # minutes after 00:00 UTC
    entry_day_offset: int  # 0 = same day as expiry, -1 = evening before (overnight strategies)
    put_dist_pct: float  # put strike vs spot at entry, % (e.g. -0.4)
    call_dist_pct: float  # call strike vs spot at entry, %
    size_mult: float  # notional per leg as a multiple of capital
    fee_pct: float  # round-trip fees, % of capital


def _ts(dt: datetime) -> int:
    return int(dt.timestamp())


def _align(df: pd.DataFrame, idx: np.ndarray) -> pd.DataFrame:
    out = df.drop_duplicates("time").set_index("time").reindex(idx)
    return out.ffill().bfill()


def path_from_marks(
    spot: pd.DataFrame, put: pd.DataFrame, call: pd.DataFrame, entry_ts: int, expiry_ts: int,
    size_mult: float, fee_pct: float,
) -> pd.DataFrame:
    """Short put + short call opened at entry_ts at the mark, marked to market each minute until expiry_ts.

    The price "at minute t" is the OPEN of candle t (the price at t:00). Real fills land seconds into the
    minute (5 Feb: bought back 11:23:07), and the put moved 1,075 -> 1,184 inside that one candle, so the
    close would overstate the loss. The candle HIGH is the worst price a buy-back could get in that minute."""
    idx = np.arange(entry_ts - entry_ts % 60, expiry_ts + 1, 60)
    s, p, c = _align(spot, idx), _align(put, idx), _align(call, idx)
    if s.open.isna().any() or p.open.isna().any() or c.open.isna().any():
        raise NoData("missing candles")
    spot0 = float(s.open.iloc[0])
    prem_p, prem_c = float(p.open.iloc[0]), float(c.open.iloc[0])
    k = 100.0 * size_mult / spot0
    pnl = k * ((prem_p - p.open.values) + (prem_c - c.open.values)) - fee_pct
    worst = k * ((prem_p - p.high.values) + (prem_c - c.high.values)) - fee_pct
    out = pd.DataFrame(
        {
            "time": idx,
            "spot": s.open.values,
            "pnl_pct": np.maximum(pnl, -100.0),
            "pnl_worst_pct": np.maximum(np.minimum(worst, pnl), -100.0),
            "put_mark": p.open.values,
            "call_mark": c.open.values,
            "put_high": p.high.values,
            "call_high": c.high.values,
        }
    )
    out.attrs.update(spot0=spot0, put_premium=prem_p, call_premium=prem_c, premium_pct=k * (prem_p + prem_c))
    return out


def _spot(underlying: str, start: int, end: int) -> pd.DataFrame:
    return delta_public.candles(config.SPOT_INDEX[underlying], "1m", start, end + 60)


def _marks(symbol: str, start: int, end: int) -> pd.DataFrame:
    return delta_public.candles(f"MARK:{symbol}", "1m", start, end + 60)


def nearest_listed(kind: str, underlying: str, target: float, expiry: date, start: int, end: int) -> tuple[str, pd.DataFrame]:
    """First listed strike, searching outward from target, that has mark candles at entry time."""
    step = config.STRIKE_STEP[underlying]
    base = round(target / step) * step
    for i in range(MAX_STRIKE_TRIES):
        for strike in ([base] if i == 0 else [base + i * step, base - i * step]):
            sym = option_symbol(kind, underlying, strike, expiry)
            df = _marks(sym, start, end)
            if len(df) and df.time.min() <= start + 300:
                return sym, df
    raise NoData(f"no listed {kind} near {target:.0f} expiring {expiry}")


def replay_legs(
    underlying: str, put_symbol: str, call_symbol: str, entry: datetime, expiry: datetime,
    contracts: float, contract_value: float, fee_usd: float,
) -> pd.DataFrame:
    """Replay specific real legs (used to check the engine against real trades)."""
    s, e = _ts(entry), _ts(expiry)
    spot = _spot(underlying, s, e)
    if spot.empty:
        raise NoData("no spot")
    spot0 = float(spot.open.iloc[0])
    size_mult = contracts * contract_value * spot0 / CAPITAL_USD
    p = path_from_marks(spot, _marks(put_symbol, s, e), _marks(call_symbol, s, e), s, e, size_mult,
                        100.0 * fee_usd / CAPITAL_USD)
    _set_leg_attrs(p, put_symbol, call_symbol, s, e)
    return p


def _set_leg_attrs(p: pd.DataFrame, put_symbol: str, call_symbol: str, entry: int, expiry: int) -> None:
    from .options import parse_symbol

    p.attrs.update(put_symbol=put_symbol, call_symbol=call_symbol, entry=entry, expiry=expiry,
                   put_strike=parse_symbol(put_symbol)[2], call_strike=parse_symbol(call_symbol)[2])


def replay_path(t: Template, expiry_day: date) -> pd.DataFrame:
    """Place the template's position on a given day and replay it to expiry with real marks."""
    exp = expiry_dt(expiry_day)
    entry = datetime(expiry_day.year, expiry_day.month, expiry_day.day, tzinfo=timezone.utc) + timedelta(
        days=t.entry_day_offset, minutes=t.entry_minute_utc
    )
    if entry >= exp:
        raise NoData("entry after expiry")
    s, e = _ts(entry), _ts(exp)
    spot = _spot(t.underlying, s, e)
    if spot.empty:
        raise NoData("no spot")
    spot0 = float(spot.open.iloc[0])
    put_sym, put = nearest_listed("put", t.underlying, spot0 * (1 + t.put_dist_pct / 100), expiry_day, s, e)
    call_sym, call = nearest_listed("call", t.underlying, spot0 * (1 + t.call_dist_pct / 100), expiry_day, s, e)
    p = path_from_marks(spot, put, call, s, e, t.size_mult, t.fee_pct)
    _set_leg_attrs(p, put_sym, call_sym, s, e)
    return p
