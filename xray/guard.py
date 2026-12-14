"""Copy guard: checks a strategy's worst replayed day against the trader's own daily loss limit.

It never closes positions or trades by itself. It allows the copy, or pauses it and offers the largest
size (in 5% steps) at which the worst replayed day fits the limit. The trader decides.
Works on strategy entries from data/store.json (scripts/build_library.py).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

STEP = 0.05
MAX_AMOUNT = 1e7


@dataclass
class GuardDecision:
    action: Literal["allow", "pause", "not_scored"]
    limit_pct: float
    amount: float
    worst_bad_pct: float | None
    worst_date: str | None
    suggested_fraction: float | None
    suggested_amount: float | None
    resized_worst_pct: float | None
    days_over_limit: int
    days_tested: int
    reasons: list[str] = field(default_factory=list)


def floor_to_step(x: float, step: float = STEP) -> float:
    return round(math.floor(x / step + 1e-9) * step, 2)


def validate(amount, limit_pct) -> tuple[float, float]:
    try:
        amount, limit = float(amount), float(limit_pct)
    except (TypeError, ValueError):
        raise ValueError("Amount and loss limit must be numbers.")
    if math.isnan(amount) or amount <= 0 or amount > MAX_AMOUNT:
        raise ValueError(f"Amount must be between $1 and ${MAX_AMOUNT:,.0f}.")
    if math.isnan(limit):
        raise ValueError("Loss limit must be a number.")
    return amount, min(max(limit, 1.0), 100.0)


def _fmt_date(d: str) -> str:
    return date.fromisoformat(d).strftime("%d %b %Y").lstrip("0")


def check(sx: dict, amount, limit_pct) -> GuardDecision:
    amount, limit = validate(amount, limit_pct)
    days = sx.get("days") or []
    over = sum(1 for d in days if d["bad_pct"] < -limit)
    worst = sx.get("worst")
    if not sx.get("enough_data") or not worst:
        return GuardDecision("not_scored", limit, amount, None, None, None, None, None, over, len(days),
                             ["Not enough trades to learn this strategy yet (needs 30), so X-ray does not score it."])
    bad = float(worst["bad_pct"])
    when = _fmt_date(worst["date"])
    if abs(bad) <= limit:
        return GuardDecision("allow", limit, amount, bad, worst["date"], 1.0, amount, bad, over, len(days),
                             [f"Worst replayed day {bad:.1f}% on {when} fits your {limit:.0f}% daily limit."])
    frac = floor_to_step(limit / abs(bad))
    reasons = [
        f"Worst replayed day {bad:.1f}% on {when} (bad case: the stop fills late or never fires) "
        f"is beyond your {limit:.0f}% daily limit.",
        f"It breached your limit on {over} of {len(days)} crash days replayed.",
    ]
    if frac > 0:
        reasons.append(f"Copying ${amount * frac:,.0f} ({frac:.0%} of ${amount:,.0f}) keeps that same day at "
                       f"{bad * frac:.1f}% of the amount you meant to put in.")
    else:
        reasons.append("No size in 5% steps keeps this strategy's worst day inside your limit.")
    return GuardDecision("pause", limit, amount, bad, worst["date"], frac, round(amount * frac, 2),
                         round(bad * frac, 2), over, len(days), reasons)
