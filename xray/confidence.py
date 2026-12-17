"""How much to trust each X-ray score, and the proof behind it. Round 1 promised scores with a confidence level.

Inputs come from the library build (scripts/build_library.py), all measured on real trades:
- trades learned: how many closed trades the exit model was trained on;
- correlation: replayed P&L vs the real P&L of every past trade;
- held: share of real trades that ended no worse than the X-ray's bad case;
- out of sample: the model trained only on trades before 28 Nov, scored on a later trade it never saw.
"""
from __future__ import annotations


def level(s: dict) -> dict:
    n = int(s.get("n_trades_learned") or 0)
    corr = s.get("correlation")
    held = s.get("share_real_ge_bad")
    oos = s.get("out_of_sample") or {}
    reasons = [f"learned from {n} real trades"]
    if corr is not None:
        reasons.append(f"replay tracks real P&L at {corr:.2f}")
    if held is not None:
        reasons.append(f"bad case held on {held:.0%} of real trades")
    miss = oos.get("real_pct") is not None and oos.get("bad_pct") is not None and oos["real_pct"] < oos["bad_pct"] - 5
    if miss:
        reasons.append("a later unseen trade lost more than the bad case")
    if not s.get("enough_data") or n < 30:
        lvl = "low"
    elif n >= 100 and (corr or 0) >= 0.8 and (held or 0) >= 0.95 and not miss:
        lvl = "high"
    elif (corr or 0) >= 0.5 and (held or 0) >= 0.85 and not miss:
        lvl = "medium"
    else:
        lvl = "low"
    return {"level": lvl, "reasons": reasons}


def proof(s: dict) -> dict | None:
    """The worst real trade, replayed: what X-ray said vs what really happened. Plus the unseen-day test."""
    c, o = s.get("worst_real_check") or {}, s.get("out_of_sample") or {}
    if c.get("real_pct") is None:
        return None
    out = {"date": c["day"], "said_pct": c["bad_pct"], "real_pct": c["real_pct"],
           "gap_pts": round(abs(c["real_pct"] - c["bad_pct"]), 2)}
    if o.get("real_pct") is not None:
        out["unseen"] = {"trained_before": o.get("cutoff"), "date": o["day"], "said_pct": o["bad_pct"],
                         "real_pct": o["real_pct"], "gap_pts": round(abs(o["real_pct"] - o["bad_pct"]), 2)}
    return out
