"""Hedge: the guard's third answer, after "block" and "resize".

For every option the position sells, buy one further out (a "wing"): a sold put gets a cheaper put below it, a sold
call a cheaper call above it. The wings cap how much a crash can take. Which wings? The guard replays the worst crash
day again with wings at a few widths on Delta's real 1-minute marks and keeps the widest (cheapest) one whose worst
minute stays inside the trader's limit. If none fits, it keeps the one that cuts the loss most and says so.

Works for Marketplace strategies (their learned template) and for the trader's own strategy (mine.Spec).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import mine

WIDTHS = (1.5, 3.0, 5.0)  # wing distance beyond each sold strike, % of spot


def from_template(name: str, template: dict) -> mine.Spec:
    """A Marketplace strategy's learned position (today's median strikes, size and entry) as a spec."""
    ist = (int(template["entry_minute_utc"]) + 330) % 1440
    if ist == mine.EXPIRY_IST_MIN:
        ist -= 1
    legs = [mine.Leg("put", "sell", float(template["put_dist_pct"])), mine.Leg("call", "sell", float(template["call_dist_pct"]))]
    return mine.Spec(name, template["underlying"], legs, float(template["size_mult"]), f"{ist // 60:02d}:{ist % 60:02d}")


def with_wings(spec: mine.Spec, width: float) -> mine.Spec:
    wings = [mine.Leg(l.kind, "buy", l.dist_pct - width if l.kind == "put" else l.dist_pct + width)
             for l in spec.legs if l.side == "sell"]
    s = mine.Spec(spec.name, spec.underlying, list(spec.legs) + wings, spec.leverage, spec.entry_ist,
                  spec.stop_loss_pct, spec.take_profit_pct)
    return s


def _deepest(spec: mine.Spec, day: date) -> dict:
    try:
        p, legs = mine.path_for_day(spec, day)
    except Exception as e:  # no prices for a wing strike that day: that width is not offered
        return {"error": str(e)}
    return {"deepest_pct": round(float(p.pnl_worst_pct.min()), 2), "end_pct": round(float(p.pnl_pct.iloc[-1]), 2), "legs": legs}


def plan(spec: mine.Spec, worst_date: str, limit_pct: float) -> dict:
    """Replay the worst day unhedged and with each wing width, in parallel; pick the hedge."""
    if not any(l.side == "sell" for l in spec.legs):
        return {"available": False, "why": "This position sells no options, so there is nothing to hedge."}
    d = date.fromisoformat(worst_date)
    specs = [spec] + [with_wings(spec, w) for w in WIDTHS]
    with ThreadPoolExecutor(max_workers=len(specs)) as pool:
        out = list(pool.map(lambda s: _deepest(s, d), specs))
    base, tries = out[0], [{"width_pct": w, **o} for w, o in zip(WIDTHS, out[1:]) if "deepest_pct" in o]
    if "deepest_pct" not in base or not tries:
        return {"available": False, "why": f"Delta has no option prices to test wings on {worst_date}."}
    fits = [t for t in tries if -t["deepest_pct"] <= limit_pct]
    pick = max(fits, key=lambda t: t["width_pct"]) if fits else max(tries, key=lambda t: t["deepest_pct"])
    if pick["deepest_pct"] <= base["deepest_pct"]:
        return {"available": False, "why": "Wings did not reduce the loss on that day."}
    # if even the hedged day is beyond the limit, the size at which it fits (5% steps), vs resizing without a hedge
    frac = 1.0 if fits else max(0.0, int(limit_pct / -pick["deepest_pct"] / 0.05 + 1e-9) * 0.05)
    plain = max(0.0, int(limit_pct / -base["deepest_pct"] / 0.05 + 1e-9) * 0.05) if base["deepest_pct"] < -limit_pct else 1.0
    return {
        "available": True, "fits": bool(fits), "date": worst_date, "limit_pct": limit_pct,
        "fraction": round(frac, 2), "fraction_without_hedge": round(plain, 2),
        "width_pct": pick["width_pct"], "unhedged_pct": base["deepest_pct"], "hedged_pct": pick["deepest_pct"],
        "wings": [l for l in pick["legs"] if l["side"] == "buy"],
        "tried": [{"width_pct": t["width_pct"], "deepest_pct": t["deepest_pct"]} for t in tries],
        "spec": with_wings(spec, pick["width_pct"]).public(),
    }
