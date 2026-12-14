"""Delta option symbols: C-BTC-71800-050226 = call, BTC, strike 71800, expiry 05 Feb 2026 12:00 UTC."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from . import config

_OPT = re.compile(r"^([CP])-([A-Z]+)-(\d+(?:\.\d+)?)-(\d{2})(\d{2})(\d{2})$")


def expiry_dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, config.EXPIRY_HOUR_UTC, tzinfo=timezone.utc)


def parse_symbol(symbol: str) -> tuple[str, str, float | None, datetime | None]:
    """-> (kind, underlying, strike, expiry). Futures/perps -> ("future", underlying, None, None)."""
    m = _OPT.match(symbol)
    if m:
        cp, und, strike, dd, mm, yy = m.groups()
        kind = "call" if cp == "C" else "put"
        return kind, und, float(strike), expiry_dt(date(2000 + int(yy), int(mm), int(dd)))
    und = symbol[:-3] if symbol.endswith(("USD", "USDT")) else symbol
    if symbol.endswith("USDT"):
        und = symbol[:-4]
    return "future", und, None, None


def option_symbol(kind: str, underlying: str, strike: float, expiry: date) -> str:
    cp = "C" if kind == "call" else "P"
    s = int(strike) if float(strike).is_integer() else strike
    return f"{cp}-{underlying}-{s}-{expiry:%d%m%y}"
