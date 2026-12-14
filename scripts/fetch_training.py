"""Replay every real options-strategy trade on Delta's 1-minute marks -> exit-model training rows.

Writes data/train/rows_{sid}.csv.gz and data/train/trades_{sid}.csv (real vs replayed P&L per trade).
Run: python scripts/fetch_training.py [strategy_id ...]
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xray import config, delta_public  # noqa: E402
from xray.exit_model import features_from_path, rows_for_trade, trade_day  # noqa: E402
from xray.profile import strangle_legs  # noqa: E402
from xray.replay import NoData, replay_legs  # noqa: E402
from xray.trades import parse_meta, parse_trades  # noqa: E402

OUT = config.DATA_DIR / "train"


def run(strategy_ids: list[int] | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    strategies = delta_public.list_strategies(cache=False)
    docs = {s["id"]: delta_public.strategy_trades(s["id"], cache=False) for s in strategies}
    metas = [m for m in parse_meta(strategies, docs) if m.is_options]
    for m in metas:
        if strategy_ids and m.id not in strategy_ids:
            continue
        trades = parse_trades(docs[m.id]["result"], m.id)
        rows, paths, summary, skipped = [], [], [], 0
        t0 = time.time()
        for t in trades:
            legs = strangle_legs(t)
            if not legs:
                skipped += 1
                continue
            p, c = legs
            try:
                path = replay_legs(p.underlying, p.symbol, c.symbol, t.entry, p.expiry, p.size, p.contract_value, t.fees_usd)
            except NoData:
                skipped += 1
                continue
            r = rows_for_trade(t, path)
            rows.append(r)
            full = features_from_path(path)
            full["pnl_worst_pct"] = path.pnl_worst_pct.values
            full["time"] = path.time.values
            full["trade_id"] = t.trade_id
            full["day"] = trade_day(t).isoformat()
            paths.append(full)
            exit_ts = int(t.exit.timestamp())
            at_exit = path[path.time <= exit_ts].pnl_pct.iloc[-1]
            summary.append({
                "trade_id": t.trade_id, "day": trade_day(t).isoformat(), "entry": t.entry.isoformat(),
                "exit": t.exit.isoformat(), "early": t.closed_before_expiry, "real_pnl_pct": t.pnl_pct,
                "replay_at_real_exit_pct": round(float(at_exit), 4), "minutes": len(r),
            })
        if rows:
            pd.concat(rows, ignore_index=True).to_csv(OUT / f"rows_{m.id}.csv.gz", index=False)
            pd.concat(paths, ignore_index=True).to_csv(OUT / f"paths_{m.id}.csv.gz", index=False)
        s = pd.DataFrame(summary)
        s.to_csv(OUT / f"trades_{m.id}.csv", index=False)
        corr = s.real_pnl_pct.corr(s.replay_at_real_exit_pct) if len(s) > 2 else float("nan")
        print(f"{m.name}: {len(s)} trades replayed, {skipped} skipped, pricing corr={corr:.3f}, "
              f"{time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run([int(a) for a in sys.argv[1:]] or None)
