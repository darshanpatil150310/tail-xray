"""Record raw Delta public API responses into tests/fixtures/ (Task 1).

Run: python scripts/probe.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xray import config, delta_public  # noqa: E402

FIX = config.ROOT / "tests" / "fixtures"


def ts(y, m, d, h=0, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp())


def save(name: str, obj) -> None:
    FIX.mkdir(parents=True, exist_ok=True)
    (FIX / name).write_text(json.dumps(obj, indent=1), encoding="utf-8")
    print(f"saved {name}")


def main() -> None:
    strategies = delta_public.get_json(f"{config.PUBLIC_CDN}/v2/strategies", cache=False)
    save("strategies.json", strategies)
    for s in strategies.get("result", []):
        sid = s.get("id")
        trades = delta_public.get_json(
            f"{config.PUBLIC_CDN}/v2/strategies/trades", {"strategy_id": sid}, cache=False
        )
        save(f"trades_{sid}.json", trades)

    marks = delta_public.candles("MARK:P-BTC-71400-050226", "1m", ts(2026, 2, 4, 12), ts(2026, 2, 5, 12, 1), cache=False)
    save("mark_P-BTC-71400-050226.json", marks.to_dict(orient="records"))
    btc_daily = delta_public.candles("BTCUSD", "1d", ts(2024, 1, 1), ts(2025, 1, 1), cache=False)
    save("btcusd_1d_2024.json", btc_daily.to_dict(orient="records"))


if __name__ == "__main__":
    main()
