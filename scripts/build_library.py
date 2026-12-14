"""Build the X-ray library: per options strategy, train the exit model, replay today's typical position
through every crash day, and run the accuracy checks. Needs scripts/fetch_training.py output first.

Writes data/store.json, data/models/{sid}.pkl, data/paths/{sid}_{YYYY-MM-DD}.csv, docs/RESULTS.md.
Run: python scripts/build_library.py [strategy_id ...]
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xray import config, delta_public  # noqa: E402
from xray.crashdays import load_crash_days  # noqa: E402
from xray.exit_model import features_from_path, train  # noqa: E402
from xray.profile import template_from_trades  # noqa: E402
from xray.replay import NoData, replay_path  # noqa: E402
from xray.scorer import fit_stats, score_path, score_trades  # noqa: E402
from xray.trades import parse_meta, parse_trades  # noqa: E402

TRAIN = config.DATA_DIR / "train"
PATHS = config.DATA_DIR / "paths"
MODELS = config.DATA_DIR / "models"
CUTOFF = date(2026, 11, 28)  # decks were written with data to this date: later trades are out-of-sample


def iso(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat()


def hidden_check(rows, paths, summary, day: str) -> dict:
    """Model trained WITHOUT `day`, scored on the real trade(s) of that day."""
    m = train(rows, exclude_dates={day})
    g = paths[paths.day == day]
    if g.empty:
        return {}
    tid = summary[summary.day == day].sort_values("real_pnl_pct").trade_id.iloc[0]
    g = g[g.trade_id == tid]
    s = score_path(m, g, g.pnl_worst_pct)
    real = float(summary[summary.trade_id == tid].real_pnl_pct.iloc[0])
    return {"day": day, "trade_id": int(tid), "real_pct": real, "likely_pct": round(s.likely_pct, 2),
            "bad_pct": round(s.bad_pct, 2), "gap_bad_pts": round(abs(real - s.bad_pct), 2),
            "likely_exit": iso(g.time.iloc[s.likely_idx]), "bad_exit": iso(g.time.iloc[s.bad_idx])}


def out_of_sample(rows, paths, summary) -> dict:
    """Model trained only on days before CUTOFF; scored on the worst real trade after it."""
    after = summary[pd.to_datetime(summary.day).dt.date >= CUTOFF]
    if after.empty:
        return {}
    worst = after.sort_values("real_pnl_pct").iloc[0]
    later_days = {d for d in rows.day.unique() if date.fromisoformat(str(d)) >= CUTOFF}
    m = train(rows, exclude_dates=later_days)
    g = paths[paths.trade_id == worst.trade_id]
    s = score_path(m, g, g.pnl_worst_pct)
    return {"cutoff": CUTOFF.isoformat(), "day": worst.day, "trade_id": int(worst.trade_id),
            "real_pct": float(worst.real_pnl_pct), "likely_pct": round(s.likely_pct, 2),
            "bad_pct": round(s.bad_pct, 2), "gap_bad_pts": round(abs(worst.real_pnl_pct - s.bad_pct), 2)}


def build_strategy(meta, trades, crash_days) -> dict:
    sid = meta.id
    rows = pd.read_csv(TRAIN / f"rows_{sid}.csv.gz")
    paths = pd.read_csv(TRAIN / f"paths_{sid}.csv.gz")
    summary = pd.read_csv(TRAIN / f"trades_{sid}.csv")
    model = train(rows)
    MODELS.mkdir(parents=True, exist_ok=True)
    (MODELS / f"{sid}.pkl").write_bytes(pickle.dumps(model))

    fit = score_trades(model, paths).merge(summary[["trade_id", "real_pnl_pct"]], on="trade_id")
    corr, share = fit_stats(fit.real_pnl_pct, fit.likely, fit.bad)
    importances = dict(zip(
        ["pnl_pct", "loss_x_premium", "minutes_held", "minutes_to_expiry", "spot_move_pct", "dist_nearest_strike_pct"],
        [round(float(x), 3) for x in (model.clf.feature_importances_ if model.clf else [0] * 6)]))

    template = template_from_trades(trades)
    days, skipped = [], 0
    PATHS.mkdir(parents=True, exist_ok=True)
    for cd in crash_days:
        expiries = [cd.date] + ([cd.date + timedelta(days=1)] if template.entry_day_offset < 0 else [])
        for exp_day in expiries:
            try:
                p = replay_path(template, exp_day)
            except NoData:
                skipped += 1
                continue
            f = features_from_path(p)
            s = score_path(model, f, p.pnl_worst_pct)
            p[["time", "spot", "pnl_pct", "pnl_worst_pct", "put_mark", "call_mark"]].round(4).to_csv(
                PATHS / f"{sid}_{exp_day.isoformat()}.csv", index=False)
            days.append({
                "date": exp_day.isoformat(), "crash_date": cd.date.isoformat(), "move_pct": round(cd.move_pct * 100, 2),
                "likely_pct": round(s.likely_pct, 2), "bad_pct": round(s.bad_pct, 2),
                "likely_exit": iso(p.time.iloc[s.likely_idx]), "bad_exit": iso(p.time.iloc[s.bad_idx]),
                "entry": iso(p.attrs["entry"]), "expiry": iso(p.attrs["expiry"]),
                "put_symbol": p.attrs["put_symbol"], "call_symbol": p.attrs["call_symbol"],
                "spot0": round(p.attrs["spot0"], 2), "premium_pct": round(p.attrs["premium_pct"], 3),
                "min_pnl_pct": round(float(p.pnl_pct.min()), 2),
            })
    worst = min(days, key=lambda d: d["bad_pct"]) if days else None
    worst_real_day = summary.sort_values("real_pnl_pct").day.iloc[0]
    return {
        "meta": asdict(meta),
        "template": asdict(template),
        "enough_data": len(summary) >= config.MIN_TRADES,
        "n_trades_learned": int(len(summary)),
        "n_training_rows": int(model.n_rows), "n_exits": int(model.n_exits),
        "early_exit_share": round(float(summary.early.mean()), 3),
        "trades_per_day": round(float((pd.to_datetime(summary.day) >= pd.to_datetime(summary.day).max()
                                       - pd.Timedelta(days=29)).sum()) / 30.0, 3),
        "correlation": round(corr, 3), "share_real_ge_bad": round(share, 3),
        "feature_importance": importances,
        "days": days, "days_tested": len(days), "days_skipped": skipped,
        "worst": worst,
        "worst_real_check": hidden_check(rows, paths, summary, worst_real_day),
        "out_of_sample": out_of_sample(rows, paths, summary),
    }


def results_md(store: dict) -> str:
    lines = [
        "# Tail X-ray results (computed by scripts/build_library.py)", "",
        f"Built {store['built_at']} from Delta public data. Today's typical position (last 20 trades), "
        "replayed on every crash day with Delta's 1-minute option marks and the learned exits.", "",
        "| Strategy | Lev | Card return | Card DD | Worst replayed (bad) | Likely | Date | Days tested | Trades | Corr | Real >= bad |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in store["strategies"].values():
        m, w = s["meta"], s["worst"] or {}
        lines.append(f"| {m['name']} | {m['leverage']:.0f}x | {m['card_return_pct']:+.2f}% | {m['card_drawdown_pct']:.2f}% | "
                     f"{w.get('bad_pct', 'n/a')}% | {w.get('likely_pct', 'n/a')}% | {w.get('date', '')} | "
                     f"{s['days_tested']} (+{s['days_skipped']} no data) | {s['n_trades_learned']} | {s['correlation']} | "
                     f"{s['share_real_ge_bad']:.0%} |")
    lines += ["", "## Hidden-day check: worst real trade, model trained without that day", "",
              "| Strategy | Day | Real | Likely | Bad case | Gap (bad vs real) |", "|---|---|---|---|---|---|"]
    for s in store["strategies"].values():
        c = s["worst_real_check"]
        if c:
            lines.append(f"| {s['meta']['name']} | {c['day']} | {c['real_pct']}% | {c['likely_pct']}% | {c['bad_pct']}% | {c['gap_bad_pts']} pts |")
    lines += ["", f"## Out-of-sample: model trained only on days before {CUTOFF}, worst real trade after it", "",
              "| Strategy | Day | Real | Likely | Bad case | Gap |", "|---|---|---|---|---|---|"]
    for s in store["strategies"].values():
        c = s["out_of_sample"]
        if c:
            lines.append(f"| {s['meta']['name']} | {c['day']} | {c['real_pct']}% | {c['likely_pct']}% | {c['bad_pct']}% | {c['gap_bad_pts']} pts |")
    return "\n".join(lines) + "\n"


def main(only: list[int]) -> None:
    t0 = time.time()
    strategies = delta_public.list_strategies(cache=False)
    docs = {s["id"]: delta_public.strategy_trades(s["id"], cache=False) for s in strategies}
    metas = [m for m in parse_meta(strategies, docs) if m.is_options and (not only or m.id in only)]
    crash = {u: load_crash_days(u) for u in ("BTC", "ETH")}
    store_path = config.DATA_DIR / "store.json"
    store = json.loads(store_path.read_text()) if store_path.exists() and only else {"strategies": {}}
    for m in metas:
        trades = parse_trades(docs[m.id]["result"], m.id)
        store["strategies"][str(m.id)] = build_strategy(m, trades, crash[m.underlying])
        s = store["strategies"][str(m.id)]
        print(f"{m.name}: worst bad {s['worst'] and s['worst']['bad_pct']}% on {s['worst'] and s['worst']['date']}, "
              f"{s['days_tested']} days, corr {s['correlation']}, {time.time() - t0:.0f}s", flush=True)
    store["built_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    store["crash_days"] = {u: [{"date": c.date.isoformat(), "move_pct": round(c.move_pct * 100, 2)} for c in v]
                           for u, v in crash.items()}
    store_path.write_text(json.dumps(store, indent=1), encoding="utf-8")
    (config.ROOT / "docs" / "RESULTS.md").write_text(results_md(store), encoding="utf-8")
    print("wrote data/store.json and docs/RESULTS.md")


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]])
