"""Plain-language story of one replayed day, built only from the replay path and its scores."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from .options import parse_symbol

IST = timezone(timedelta(hours=5, minutes=30))


def _ist(ts) -> str:
    if isinstance(ts, str):
        dt = datetime.fromisoformat(ts)
    else:
        dt = datetime.fromtimestamp(int(ts), timezone.utc)
    return dt.astimezone(IST).strftime("%H:%M IST")


def _ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp())


def explain(name: str, day: dict, path: pd.DataFrame, limit_pct: float) -> list[str]:
    _, und, put_k, exp = parse_symbol(day["put_symbol"])
    call_k = parse_symbol(day["call_symbol"])[2]
    t0 = int(path.time.iloc[0])
    put0 = float(path.put_mark.iloc[0])
    out = [
        f"At {_ist(t0)} {name} sells the {put_k:,.0f} put and the {call_k:,.0f} call expiring "
        f"{exp.astimezone(IST):%d %b %Y %H:%M} IST, collecting {day['premium_pct']:.1f}% of capital in premium "
        f"(spot {path.spot.iloc[0]:,.0f})."
    ]
    below = path[path.spot < put_k]
    above = path[path.spot > call_k]
    crossings = []
    if len(below):
        crossings.append((int(below.time.iloc[0]), f"{und} fell through the {put_k:,.0f} put strike"))
    if len(above):
        crossings.append((int(above.time.iloc[0]), f"{und} rose through the {call_k:,.0f} call strike"))
    crossings.sort()
    if crossings:
        t, what = crossings[0]
        out.append(f"At {_ist(t)} {what}; from here every move against it costs more than the premium earned.")
    if len(crossings) > 1:
        t, what = crossings[1]
        out.append(f"At {_ist(t)} it swung the other way: {what}.")
    breach = path[path.pnl_pct <= -limit_pct]
    if len(breach):
        r = breach.iloc[0]
        out.append(f"At {_ist(r.time)} the loss reached {r.pnl_pct:.1f}%, past your {limit_pct:.0f}% limit. "
                   f"The guard would pause new copies here and send one alert.")
    else:
        out.append(f"It stays inside your {limit_pct:.0f}% limit all day "
                   f"(worst minute {path.pnl_pct.min():.1f}%).")
    out.append(f"Its usual exit, learned from its own trades, closes at {_ist(day['likely_exit'])} at "
               f"{day['likely_pct']:.1f}%. If the stop fills late or never fires, the bad case is "
               f"{day['bad_pct']:.1f}% ({_ist(day['bad_exit'])}).")
    bt = _ts(day["bad_exit"])
    at = path[path.time <= bt]
    if len(at) and put0 > 0:
        mult = float(at.put_mark.iloc[-1]) / put0
        if mult >= 1.5:
            out.append(f"By then the put costs {mult:.1f}× what it was sold for.")
    return out
