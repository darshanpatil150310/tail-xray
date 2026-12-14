# Tail X-ray results (computed by scripts/build_library.py)

Built 2026-12-14T21:31:16+00:00 from Delta public data. Today's typical position (last 20 trades), replayed on every crash day with Delta's 1-minute option marks and the learned exits.

| Strategy | Lev | Card return | Card DD | Worst replayed (bad) | Likely | Date | Days tested | Trades | Corr | Real >= bad |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 25x | +34.34% | 36.98% | -50.34% | -1.27% | 2026-12-05 | 30 (+0 no data) | 204 | 0.892 | 100% |
| BTC Consistent Strangles | 15x | +29.58% | 5.64% | -86.38% | -5.62% | 2026-12-05 | 57 (+3 no data) | 66 | 0.756 | 100% |
| BTC Profit Engine | 25x | -4.61% | 12.72% | -58.41% | -0.49% | 2026-12-03 | 30 (+0 no data) | 119 | 0.375 | 100% |
| ETH Consistent Strangles | 10x | -4.14% | 26.58% | -100.0% | -61.94% | 2025-02-03 | 175 (+5 no data) | 49 | 0.995 | 100% |
| ETH Night Premium Pro | 25x | +4.81% | 13.93% | -100.0% | -100.0% | 2024-05-21 | 175 (+5 no data) | 30 | 0.835 | 93% |

## Hidden-day check: worst real trade, model trained without that day

| Strategy | Day | Real | Likely | Bad case | Gap (bad vs real) |
|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 2026-02-05 | -44.42% | -14.35% | -41.95% | 2.47 pts |
| BTC Consistent Strangles | 2026-11-15 | -6.51% | -7.15% | -19.85% | 13.34 pts |
| BTC Profit Engine | 2026-12-02 | -2.77% | -1.97% | -4.23% | 1.46 pts |
| ETH Consistent Strangles | 2026-12-05 | -34.7% | -34.95% | -43.45% | 8.75 pts |
| ETH Night Premium Pro | 2026-12-04 | -8.01% | -4.83% | -9.23% | 1.22 pts |

## Out-of-sample: model trained only on days before 2026-11-28, worst real trade after it

| Strategy | Day | Real | Likely | Bad case | Gap |
|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 2026-11-30 | -3.62% | -3.5% | -4.47% | 0.85 pts |
| BTC Consistent Strangles | 2026-12-03 | -6.49% | -6.13% | -58.84% | 52.35 pts |
| BTC Profit Engine | 2026-12-02 | -2.77% | -3.87% | -4.23% | 1.46 pts |
| ETH Consistent Strangles | 2026-12-05 | -34.7% | -34.95% | -43.45% | 8.75 pts |
| ETH Night Premium Pro | 2026-12-04 | -8.01% | -4.35% | -9.23% | 1.22 pts |
