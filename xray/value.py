"""Value for Delta, computed from the X-ray library and live AUM.

- capital_over_limit_usd: copied capital in strategies whose worst replayed day breaks the trader's limit
  (money that would meet a crash bigger than its owner accepts).
- strategies_kept_by_resize: strategies the guard pauses but that still fit at a smaller size, i.e. a copy
  (and its fees) kept instead of a trader who skips the strategy or quits after the crash.
- fee_per_day_resized_usd: Delta fee revenue per day from one resized copy of `amount`
  = amount x fraction x size_mult (notional per leg) x 2 legs x 2 fills (open + close) x 0.03% x trades/day.
"""
from __future__ import annotations

from . import config
from .guard import check

LEGS = 2
FILLS_PER_TRADE = 2


def fee_per_day(amount: float, size_mult: float, trades_per_day: float) -> float:
    return amount * size_mult * LEGS * FILLS_PER_TRADE * config.FEE_RATE * trades_per_day


def calculator(summary: dict, strategies: list[dict], traders: int, quit_pct: float) -> dict:
    """Delta's side, for `traders` copiers who each put `amount` into these strategies (spread like today's real
    copiers: by each strategy's live subscriber count). Every rate comes from the library; quit_pct (how many
    traders leave after a loss beyond their own limit) is the one assumption, and it is a slider.

    - at_risk: copiers whose strategy's worst replayed day breaks their limit.
    - kept_by_guard: of those, the ones who would have quit after that day and instead stay, because the guard
      sized them down before it (only where a size fits).
    - fees: 0.03% of notional per fill (Delta's fee), from each strategy's real trades per day and size.
    """
    rows = {r["id"]: r for r in summary["rows"]}
    subs = {s["meta"]["id"]: max(0, int(s["meta"].get("traders") or 0)) for s in strategies}
    total = sum(subs.values()) or len(subs) or 1
    at_risk = kept = fee_kept_day = fee_all_day = fee_guard_day = 0.0
    for sid, n in subs.items():
        share = (n if sum(subs.values()) else 1) / total
        r, cnt = rows[sid], traders * share
        full = r["fee_per_day_full_usd"]
        fee_all_day += cnt * full
        if r["action"] == "pause":
            at_risk += cnt
            if r["fraction"]:
                k = cnt * quit_pct / 100
                kept += k
                fee_kept_day += k * full  # a kept trader keeps trading at full size the next month
                fee_guard_day += cnt * (r["fee_per_day_resized_usd"] or 0)
            else:
                fee_guard_day += 0
        else:
            fee_guard_day += cnt * full
    return {
        "traders": traders, "quit_pct": quit_pct,
        "at_risk_traders": round(at_risk), "kept_traders": round(kept),
        "fees_per_month_usd": round(fee_all_day * 30, 2),
        "fees_per_month_with_guard_usd": round(fee_guard_day * 30, 2),
        "fees_saved_per_year_usd": round(fee_kept_day * 365, 2),
        "volume_per_month_usd": round(fee_all_day * 30 / config.FEE_RATE, 0),
    }


def value_summary(strategies: list[dict], limit_pct: float, amount: float = 500.0) -> dict:
    rows, over_cap, scored_cap, paused, kept = [], 0.0, 0.0, 0, 0
    for s in strategies:
        d = check(s, amount, limit_pct)
        aum = float(s["meta"].get("allocated_usd") or 0)
        size_mult = float((s.get("template") or {}).get("size_mult") or 0)
        tpd = float(s.get("trades_per_day") or 0)
        row = {"name": s["meta"]["name"], "id": s["meta"].get("id"), "action": d.action, "aum_usd": aum,
               "worst_bad_pct": d.worst_bad_pct, "fraction": d.suggested_fraction,
               "fee_per_day_full_usd": round(fee_per_day(amount, size_mult, tpd), 4),
               "fee_per_day_resized_usd": None}
        if d.action != "not_scored":
            scored_cap += aum
        if d.action == "pause":
            paused += 1
            over_cap += aum
            if d.suggested_fraction:
                kept += 1
                row["fee_per_day_resized_usd"] = round(fee_per_day(amount * d.suggested_fraction, size_mult, tpd), 4)
        rows.append(row)
    return {
        "limit_pct": d.limit_pct if strategies else limit_pct,
        "amount": amount,
        "capital_over_limit_usd": round(over_cap, 2),
        "scored_capital_usd": round(scored_cap, 2),
        "share_over_limit": round(over_cap / scored_cap, 4) if scored_cap else 0.0,
        "strategies_paused": paused,
        "strategies_kept_by_resize": kept,
        "fee_per_day_kept_usd": round(sum(r["fee_per_day_resized_usd"] or 0 for r in rows), 4),
        "rows": rows,
    }
