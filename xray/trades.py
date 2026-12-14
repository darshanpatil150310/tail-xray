"""Parse Delta Algo Marketplace trade logs (/v2/strategies/trades) into round-trip trades."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from .options import parse_symbol

EARLY_EXIT_SLACK = timedelta(seconds=60)  # exits within a minute of 12:00 UTC expiry = settlement


@dataclass
class Leg:
    symbol: str
    kind: Literal["call", "put", "future"]
    underlying: str
    strike: float | None
    expiry: datetime | None
    side: Literal["buy", "sell"]  # side of the ENTRY fill
    size: float  # contracts
    contract_value: float  # underlying per contract
    entry_price: float
    exit_price: float


@dataclass
class Trade:
    strategy_id: int
    trade_id: int
    entry: datetime
    exit: datetime
    legs: list[Leg]
    pnl_pct: float  # % of strategy capital (Delta's trade "roi")
    closed_before_expiry: bool
    fees_usd: float = 0.0  # sum of fill commissions (P&L is on $1,000 capital)


@dataclass
class StrategyMeta:
    id: int
    name: str
    leverage: float
    is_options: bool
    underlying: str
    allocated_usd: float
    traders: int
    card_return_pct: float
    card_drawdown_pct: float
    n_trades: int


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _vwap(fills: list[dict]) -> float:
    size = sum(float(f["size"]) for f in fills)
    return sum(float(f["size"]) * float(f["price"]) for f in fills) / size if size else 0.0


def parse_trade(raw: dict, strategy_id: int) -> Trade | None:
    """One round trip. Returns None for a trade still open (fills on one side only)."""
    fills = sorted(raw["fills"], key=lambda f: f["created_at"])
    if not fills:
        return None
    entry_side = fills[0]["side"]
    entries = [f for f in fills if f["side"] == entry_side]
    exits = [f for f in fills if f["side"] != entry_side]
    if not exits:
        return None
    legs: list[Leg] = []
    for symbol in dict.fromkeys(f["product_symbol"] for f in entries):
        le = [f for f in entries if f["product_symbol"] == symbol]
        lx = [f for f in exits if f["product_symbol"] == symbol]
        kind, und, strike, expiry = parse_symbol(symbol)
        legs.append(
            Leg(
                symbol=symbol,
                kind=kind,
                underlying=und,
                strike=strike,
                expiry=expiry,
                side=entry_side,
                size=sum(float(f["size"]) for f in le),
                contract_value=float(le[0]["contract_value"]),
                entry_price=_vwap(le),
                exit_price=_vwap(lx),
            )
        )
    entry = _ts(entries[0]["created_at"])
    exit_ = _ts(exits[-1]["created_at"])
    expiries = [l.expiry for l in legs if l.expiry is not None]
    early = bool(expiries) and exit_ < min(expiries) - EARLY_EXIT_SLACK
    return Trade(
        strategy_id=strategy_id,
        trade_id=int(raw["trade_id"]),
        entry=entry,
        exit=exit_,
        legs=legs,
        pnl_pct=float(raw["roi"]),
        closed_before_expiry=early,
        fees_usd=sum(float(f.get("commission") or 0) for f in fills),
    )


def parse_trades(raw: list[dict], strategy_id: int) -> list[Trade]:
    out = [t for t in (parse_trade(r, strategy_id) for r in raw) if t is not None]
    return sorted(out, key=lambda t: t.entry)


_LEV = re.compile(r"(\d+(?:\.\d+)?)\s*x\s*leverage", re.I)


def parse_meta(strategies: list[dict], trades_docs: dict[int, dict]) -> list[StrategyMeta]:
    """Card data: strategies (stats: aum, subscribers; tags) + trade-log meta (roi, max_drawdown, no_of_trades)."""
    metas = []
    for s in strategies:
        doc = trades_docs.get(s["id"], {})
        meta = doc.get("meta", {}) or {}
        tags = s.get("tags") or []
        lev = next((float(m.group(1)) for t in tags if (m := _LEV.search(t))), None)
        if lev is None:
            lev = float((s.get("specs") or {}).get("leg_1", {}).get("leverage", 1))
        fills = [f for t in doc.get("result", []) for f in t.get("fills", [])]
        symbol = fills[0]["product_symbol"] if fills else (s.get("positions") or [{}])[0].get("product_symbol", "")
        underlying = parse_symbol(symbol)[1] if symbol else s["name"].split()[0]
        stats = s.get("stats") or {}
        metas.append(
            StrategyMeta(
                id=int(s["id"]),
                name=s["name"],
                leverage=lev,
                is_options="Options" in tags,
                underlying=underlying,
                allocated_usd=float(stats.get("aum") or 0),
                traders=int(stats.get("subscribers") or 0),
                card_return_pct=float(meta.get("roi") or 0),
                card_drawdown_pct=float(meta.get("max_drawdown") or 0),
                n_trades=int(meta.get("no_of_trades") or 0),
            )
        )
    return metas
