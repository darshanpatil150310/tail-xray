"""Live position watch: the guard after the copy, on the trader's real open positions on Delta.

Every minute the page asks for the open option positions (Delta's /v2/positions/margined, signed) and checks:
- today's open P&L, as % of the capital the trader put in;
- an instant X-ray of what is open right now: the loss if the underlying moved by the library's crash size (8%)
  up or down from here and the options settled there (sold options pay their intrinsic value).
If the real open loss reaches 80% of the trader's daily limit the watch says "near"; past it, "over". Near or over,
new copies pause and one Telegram alert goes out. If only the crash view breaks the limit it says "exposed": a
warning, no pause. The watch never closes a position: the trader decides.
"""
from __future__ import annotations

CRASH_MOVE_PCT = 8.0  # the crash-library threshold: a day that moved 8%+ from the open
NEAR = 0.8


def _parse(symbol: str):
    kind, und, strike, _ = symbol.split("-")
    return {"C": "call", "P": "put"}[kind], und, float(strike)


def check(positions: list[dict], spots: dict[str, float], capital: float, limit_pct: float) -> dict:
    legs, pnl = [], 0.0
    for p in positions:
        sym = p.get("product_symbol") or ""
        size = float(p.get("size") or 0)
        if not size or sym[:2] not in ("C-", "P-"):
            continue
        kind, und, strike = _parse(sym)
        cv = float((p.get("product") or {}).get("contract_value") or 0.001)
        legs.append({"symbol": sym, "underlying": und, "kind": kind, "strike": strike, "size": size, "cv": cv,
                     "entry": float(p.get("entry_price") or 0), "mark": float(p.get("mark_price") or 0),
                     "pnl_usd": float(p.get("unrealized_pnl") or 0)})
        pnl += float(p.get("unrealized_pnl") or 0)
    if not legs:
        return {"status": "flat", "positions": [], "pnl_usd": 0.0, "pnl_pct": 0.0, "limit_pct": limit_pct,
                "why": "No open option positions on Delta."}

    def value_at(move: float) -> float:  # P&L change vs now if spot jumps by `move`% and options settle there
        out = 0.0
        for l in legs:
            s = spots.get(l["underlying"])
            if not s:
                continue
            s1 = s * (1 + move / 100)
            intrinsic = max(s1 - l["strike"], 0) if l["kind"] == "call" else max(l["strike"] - s1, 0)
            out += l["size"] * l["cv"] * (intrinsic - l["mark"])  # size < 0 for sold options
        return out

    down, up = value_at(-CRASH_MOVE_PCT), value_at(CRASH_MOVE_PCT)
    crash_usd = min(down, up) + pnl
    pnl_pct, crash_pct = 100 * pnl / capital, max(-100.0, 100 * crash_usd / capital)
    # The real open loss decides the pause; the crash view is a warning (it has not happened).
    status = ("over" if -pnl_pct >= limit_pct else "near" if -pnl_pct >= NEAR * limit_pct
              else "exposed" if -crash_pct >= limit_pct else "ok")
    side = "down" if down <= up else "up"
    why = (f"Open P&L {pnl_pct:+.1f}% of your ${capital:,.0f}. If {legs[0]['underlying']} moved {CRASH_MOVE_PCT:.0f}% "
           f"{side} from here, these positions would be at {crash_pct:+.1f}%, against your {limit_pct:.0f}% limit.")
    return {"status": status, "pnl_usd": round(pnl, 2), "pnl_pct": round(pnl_pct, 2), "crash_pct": round(crash_pct, 2),
            "crash_side": side, "crash_move_pct": CRASH_MOVE_PCT, "limit_pct": limit_pct, "capital": capital,
            "positions": [{k: v for k, v in l.items() if k != "cv"} for l in legs], "why": why,
            "pause_new_copies": status in ("near", "over")}
