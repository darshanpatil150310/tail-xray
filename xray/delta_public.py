"""Public (no-key) Delta Exchange client with a disk cache."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import httpx
import pandas as pd

from . import config

_HEADERS = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}


def _cache_path(url: str, params: dict | None) -> Path:
    key = url + "?" + json.dumps(params or {}, sort_keys=True)
    return config.CACHE_DIR / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")


def get_json(url: str, params: dict | None = None, cache: bool = True, retries: int = 4) -> dict:
    """GET a JSON document, reading/writing the disk cache. Retries HTTP 429 after X-RATE-LIMIT-RESET (ms),
    and dropped connections / timeouts / 5xx with exponential backoff."""
    path = _cache_path(url, params)
    if cache and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    for attempt in range(retries + 1):
        try:
            resp = httpx.get(url, params=params, headers=_HEADERS, timeout=30)
        except httpx.TransportError:
            if attempt >= retries:
                raise
            time.sleep(2**attempt)
            continue
        if resp.status_code == 429 and attempt < retries:
            wait_ms = float(resp.headers.get("X-RATE-LIMIT-RESET", "1000"))
            time.sleep(min(wait_ms / 1000.0, 30))
            continue
        if resp.status_code >= 500 and attempt < retries:
            time.sleep(2**attempt)
            continue
        resp.raise_for_status()
        data = resp.json()
        if cache:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf-8")
            except OSError:
                pass  # read-only host: serve the data without caching it
        return data
    raise RuntimeError("unreachable")


def list_strategies(cache: bool = True) -> list[dict]:
    return get_json(f"{config.PUBLIC_CDN}/v2/strategies", cache=cache).get("result", [])


def strategy_trades(strategy_id: int, cache: bool = True) -> dict:
    """Full trade log document: {"meta": card stats (roi, max_drawdown, no_of_trades, sharpe_ratio...),
    "result": [trades with fills]}. (/v2/live_analytics from the deck returns 404; meta replaces it.)"""
    return get_json(f"{config.PUBLIC_CDN}/v2/strategies/trades", {"strategy_id": strategy_id}, cache=cache)


def candles(symbol: str, resolution: str, start: int, end: int, cache: bool = True) -> pd.DataFrame:
    """OHLC candles between start and end (UTC seconds), paginated in MAX_CANDLES windows."""
    step = config.RESOLUTION_SECONDS[resolution] * config.MAX_CANDLES
    rows: list[dict] = []
    t = start
    while t < end:
        t_end = min(t + step, end)
        data = get_json(
            f"{config.PUBLIC_API}/v2/history/candles",
            {"resolution": resolution, "symbol": symbol, "start": t, "end": t_end},
            cache=cache,
        )
        rows.extend(data.get("result", []) or [])
        t = t_end
    cols = ["time", "open", "high", "low", "close"]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)[cols]
    df = df.drop_duplicates("time").sort_values("time").reset_index(drop=True)
    return df[(df.time >= start) & (df.time < end)].reset_index(drop=True)
