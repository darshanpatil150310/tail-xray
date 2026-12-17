"""X-ray your own strategy: a trader's own options position, replayed on Delta's real 1-minute option marks.

The trader describes the position the way they would trade it: which underlying, which legs (sell or buy a put
and/or a call, placed a % away from spot), how big (notional per leg as a multiple of capital, i.e. leverage),
when it opens (IST) and their exit rules (stop loss, take profit). Every crash day is then replayed minute by
minute with the same engine the Marketplace X-ray uses: the listed strikes nearest the target, priced with Delta's
own mark candles, fees included, the stop filled one minute late at that minute's worst price.

Nothing here is a forecast: it is what that exact position would have done on days that really happened.
"""
from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import config
from .options import expiry_dt
from .replay import NoData, _align, _spot, nearest_listed

IST = timedelta(hours=5, minutes=30)
EXPIRY_IST_MIN = (config.EXPIRY_HOUR_UTC * 60) + 330  # 17:30 IST
MAX_LEGS = 4
BATCH_MAX = 8
SERIES_POINTS = 240


class SpecError(ValueError):
    pass


@dataclass
class Leg:
    kind: str  # put | call
    side: str  # sell | buy
    dist_pct: float  # strike vs spot at entry, %


@dataclass
class Spec:
    name: str
    underlying: str
    legs: list[Leg]
    leverage: float  # notional per leg as a multiple of capital
    entry_ist: str  # "HH:MM"
    stop_loss_pct: float = 0.0  # 0 = no stop
    take_profit_pct: float = 0.0  # 0 = none
    entry_minute_utc: int = field(init=False, default=0)
    entry_day_offset: int = field(init=False, default=0)

    def __post_init__(self):
        h, m = (int(x) for x in self.entry_ist.split(":"))
        ist_min = h * 60 + m
        # Daily options expire 17:30 IST. A time after that opens the evening before (an overnight position).
        self.entry_day_offset = -1 if ist_min >= EXPIRY_IST_MIN else 0
        self.entry_minute_utc = (ist_min - 330) % 1440

    def public(self) -> dict:
        return {"name": self.name, "underlying": self.underlying, "leverage": self.leverage, "entry_ist": self.entry_ist,
                "stop_loss_pct": self.stop_loss_pct, "take_profit_pct": self.take_profit_pct,
                "legs": [l.__dict__ for l in self.legs]}


def parse(raw: dict) -> Spec:
    """Validate a spec from the browser. Every bound is enforced here, not only in the form."""
    if not isinstance(raw, dict):
        raise SpecError("Send the strategy as an object.")
    name = str(raw.get("name") or "My strategy").strip()[:60] or "My strategy"
    und = str(raw.get("underlying") or "").upper()
    if und not in config.SPOT_INDEX:
        raise SpecError("Underlying must be BTC or ETH.")
    legs_raw = raw.get("legs") or []
    if not isinstance(legs_raw, list) or not 1 <= len(legs_raw) <= MAX_LEGS:
        raise SpecError(f"Use 1 to {MAX_LEGS} legs.")
    legs = []
    for l in legs_raw:
        kind, side = str(l.get("kind", "")).lower(), str(l.get("side", "")).lower()
        if kind not in ("put", "call") or side not in ("sell", "buy"):
            raise SpecError("Each leg is a put or a call, sold or bought.")
        dist = _num(l.get("dist_pct"), -40, 40, "Strike distance")
        legs.append(Leg(kind, side, dist))
    lev = _num(raw.get("leverage"), 0.1, 50, "Leverage")
    entry = str(raw.get("entry_ist") or "")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", entry):
        raise SpecError("Entry time is HH:MM (IST).")
    if entry == "17:30":
        raise SpecError("17:30 IST is the expiry itself: pick an earlier time, or a later one to open the evening before.")
    sl = _num(raw.get("stop_loss_pct") or 0, 0, 100, "Stop loss")
    tp = _num(raw.get("take_profit_pct") or 0, 0, 500, "Take profit")
    return Spec(name, und, legs, lev, entry, sl, tp)


def _num(v, lo: float, hi: float, label: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise SpecError(f"{label} must be a number.")
    if not math.isfinite(x) or not lo <= x <= hi:
        raise SpecError(f"{label} must be between {lo:g} and {hi:g}.")
    return x


# ---------------------------------------------------------------- replay ----------------------------------------
def fee_pct(spec: Spec) -> float:
    """0.03% of notional per fill, open and close, every leg, as % of capital."""
    return config.FEE_RATE * 100 * spec.leverage * 2 * len(spec.legs)


def path_for_day(spec: Spec, expiry_day: date) -> tuple[pd.DataFrame, list[dict]]:
    exp = expiry_dt(expiry_day)
    entry = datetime(expiry_day.year, expiry_day.month, expiry_day.day, tzinfo=timezone.utc) + timedelta(
        days=spec.entry_day_offset, minutes=spec.entry_minute_utc)
    s, e = int(entry.timestamp()), int(exp.timestamp())
    spot = _spot(spec.underlying, s, e)
    if spot.empty:
        raise NoData("no spot")
    spot0 = float(spot.open.iloc[0])
    idx = np.arange(s - s % 60, e + 1, 60)
    sp = _align(spot, idx)
    k = 100.0 * spec.leverage / spot0
    pnl = np.full(len(idx), -fee_pct(spec))
    worst = pnl.copy()
    legs_out = []
    # the legs' option prices are fetched in parallel: each is its own Delta call
    with ThreadPoolExecutor(max_workers=len(spec.legs)) as pool:
        found = list(pool.map(lambda l: nearest_listed(l.kind, spec.underlying, spot0 * (1 + l.dist_pct / 100),
                                                       expiry_day, s, e), spec.legs))
    for leg, (sym, marks) in zip(spec.legs, found):
        m = _align(marks, idx)
        if m.open.isna().any():
            raise NoData("missing candles")
        p0, sign = float(m.open.iloc[0]), (1.0 if leg.side == "sell" else -1.0)
        adverse = m.high.values if leg.side == "sell" else m.low.values  # the worst fill inside each minute
        pnl += k * sign * (p0 - m.open.values)
        worst += k * sign * (p0 - adverse)
        legs_out.append({"symbol": sym, "side": leg.side, "kind": leg.kind, "premium": round(p0, 2),
                         "strike": float(sym.split("-")[2])})
    out = pd.DataFrame({"time": idx, "spot": sp.open.values, "pnl_pct": np.maximum(pnl, -100.0),
                        "pnl_worst_pct": np.maximum(np.minimum(worst, pnl), -100.0)})
    out.attrs.update(spot0=spot0, entry=s, expiry=e)
    return out, legs_out


def apply_exits(p: pd.DataFrame, spec: Spec) -> dict:
    """The trader's own rules: stop loss filled one minute late at that minute's worst price; take profit at the
    mark; otherwise held to expiry."""
    pnl, worst = p.pnl_pct.values, p.pnl_worst_pct.values
    n = len(pnl)
    i_sl = next((i for i in range(n) if spec.stop_loss_pct and pnl[i] <= -spec.stop_loss_pct), None)
    i_tp = next((i for i in range(n) if spec.take_profit_pct and pnl[i] >= spec.take_profit_pct), None)
    if i_sl is not None and (i_tp is None or i_sl <= i_tp):
        j = min(i_sl + 1, n - 1)
        return {"exit_idx": j, "exit_pct": float(worst[j]), "exit_reason": "stop loss",
                "stop_slip_pct": float(worst[j] + spec.stop_loss_pct)}
    if i_tp is not None:
        return {"exit_idx": i_tp, "exit_pct": float(pnl[i_tp]), "exit_reason": "take profit"}
    return {"exit_idx": n - 1, "exit_pct": float(pnl[-1]), "exit_reason": "held to expiry"}


def replay_day(spec: Spec, day: dict) -> dict:
    d = date.fromisoformat(day["date"])
    try:
        p, legs = path_for_day(spec, d)
    except NoData as e:
        return {"date": day["date"], "move_pct": day["move_pct"], "error": f"Delta has no option prices for this day ({e})"}
    except Exception as e:  # network: report it, never invent a number
        return {"date": day["date"], "move_pct": day["move_pct"], "error": f"Could not load Delta data: {e}"}
    ex = apply_exits(p, spec)
    j = ex["exit_idx"]
    step = max(1, math.ceil(len(p) / SERIES_POINTS))
    keep = sorted(set(range(0, len(p), step)) | {j, len(p) - 1})
    q = p.iloc[keep]
    return {
        "date": day["date"], "move_pct": day["move_pct"], "legs": legs, "spot0": round(p.attrs["spot0"], 2),
        "entry": datetime.fromtimestamp(p.attrs["entry"], timezone.utc).isoformat(),
        "expiry": datetime.fromtimestamp(p.attrs["expiry"], timezone.utc).isoformat(),
        "exit_time": int(p.time.iloc[j]), "exit_pct": round(ex["exit_pct"], 2), "exit_reason": ex["exit_reason"],
        "deepest_pct": round(float(p.pnl_worst_pct.iloc[: j + 1].min()), 2),
        "hold_to_expiry_pct": round(float(p.pnl_pct.iloc[-1]), 2),
        "series": {"time": q.time.astype(int).tolist(), "spot": q.spot.round(2).tolist(), "pnl_pct": q.pnl_pct.round(3).tolist()},
    }


def crash_days(store: dict, underlying: str) -> list[dict]:
    """Biggest moves first: the days most likely to hurt are tested before the rest."""
    return sorted(store["crash_days"][underlying], key=lambda d: -d["move_pct"])


def run(spec: Spec, store: dict, offset: int = 0, count: int = 6) -> dict:
    days = crash_days(store, spec.underlying)
    count = max(1, min(count, BATCH_MAX))
    batch = days[offset: offset + count]
    with ThreadPoolExecutor(max_workers=len(batch) or 1) as pool:
        results = list(pool.map(lambda d: replay_day(spec, d), batch))
    return {"spec": spec.public(), "fee_pct": round(fee_pct(spec), 3), "offset": offset, "next_offset": offset + len(batch),
            "total_days": len(days), "results": results}


# ---------------------------------------------------------------- live: the same position today --------------
def _expiry_of(symbol: str) -> datetime:
    d = symbol.split("-")[-1]
    return datetime(2000 + int(d[4:6]), int(d[2:4]), int(d[0:2]), config.EXPIRY_HOUR_UTC, tzinfo=timezone.utc)


def today(spec: Spec, chain: list[dict], amount: float, fraction: float = 1.0, now: datetime | None = None) -> dict:
    """The position on Delta right now: soonest open expiry, listed strikes nearest the spec, live marks, and
    contracts for this amount (contracts = amount * fraction * leverage / (spot * contract_value))."""
    now = now or datetime.now(timezone.utc)
    live = [t for t in chain if t.get("mark_price") and _expiry_of(t["symbol"]) > now]
    if not live:
        raise NoData("no open option expiries on Delta right now")
    exp = min(_expiry_of(t["symbol"]) for t in live)
    live = [t for t in live if _expiry_of(t["symbol"]) == exp]
    spot = float(next(t.get("spot_price") or t["greeks"]["spot"] for t in live))
    legs, premium = [], 0.0
    for leg in spec.legs:
        pool = [t for t in live if t["contract_type"] == f"{leg.kind}_options"]
        if not pool:
            raise NoData(f"no live {leg.kind}s")
        target = spot * (1 + leg.dist_pct / 100)
        t = min(pool, key=lambda x: abs(float(x["strike_price"]) - target))
        cv, mark = float(t.get("contract_value") or 0.001), float(t["mark_price"])
        size = max(1, math.floor(amount * fraction * spec.leverage / (spot * cv)))
        tick = float(t.get("tick_size") or 0.1)
        # post-only must rest on the book: a buy sits below the mark, a sell above it (else Delta refuses it as
        # "immediate_execution_post_only")
        px = mark * 0.9 if leg.side == "buy" else mark * 1.1
        limit = max(round((math.floor if leg.side == "buy" else math.ceil)(px / tick) * tick, 8), tick)
        legs.append({"symbol": t["symbol"], "product_id": t.get("product_id"), "kind": leg.kind, "side": leg.side,
                     "strike": float(t["strike_price"]), "mark_price": mark, "size": size,
                     "limit_price": f"{limit:.8f}".rstrip("0").rstrip("."),
                     "notional_usd": round(size * cv * spot, 2), "premium_usd": round(size * cv * mark, 2)})
        premium += (1 if leg.side == "sell" else -1) * size * cv * mark
    return {"spot": spot, "expiry": exp.isoformat(), "legs": legs, "net_premium_usd": round(premium, 2),
            "minutes_to_expiry": int((exp - now).total_seconds() // 60)}


def stress(live: dict, amount: float, move_pct: float) -> dict:
    """A crash worse than history, on today's real position: the underlying jumps `move_pct` (up and down) before
    expiry, nothing is closed on the way (the stop never fires), and the options settle at their intrinsic value.
    Uses today's live strikes, sizes and premiums from `today()`."""
    spot = live["spot"]

    def pnl(move: float) -> float:
        s1, out = spot * (1 + move / 100), 0.0
        for l in live["legs"]:
            cv = l["notional_usd"] / (l["size"] * spot)
            intrinsic = max(s1 - l["strike"], 0) if l["kind"] == "call" else max(l["strike"] - s1, 0)
            payoff = l["size"] * cv * intrinsic
            fee = config.FEE_RATE * l["notional_usd"]
            out += (l["premium_usd"] - payoff if l["side"] == "sell" else payoff - l["premium_usd"]) - fee
        return out

    down, up = pnl(-abs(move_pct)), pnl(abs(move_pct))
    worst = min(down, up)
    return {"move_pct": abs(move_pct), "down_pct": round(max(-100.0, 100 * down / amount), 2),
            "up_pct": round(max(-100.0, 100 * up / amount), 2),
            "worst_pct": round(max(-100.0, 100 * worst / amount), 2), "side": "down" if down <= up else "up",
            "spot": spot, "expiry": live["expiry"]}


def guard(worst_exit_pct: float | None, limit_pct: float) -> dict:
    """Same rule as the Marketplace guard: if the worst replayed day loses more than the limit, pause and offer
    the size at which that day would have stopped exactly at the limit."""
    if worst_exit_pct is None:
        return {"action": "not_scored", "fraction": None}
    loss = -worst_exit_pct
    if loss <= limit_pct:
        return {"action": "allow", "fraction": 1.0}
    return {"action": "pause", "fraction": round(max(0.0, min(1.0, limit_pct / loss)), 4)}
