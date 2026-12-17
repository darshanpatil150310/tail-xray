"""Signed Delta Exchange client for TESTNET orders (no real funds), plus resized copy-order construction.

Auth (docs.delta.exchange): headers api-key, timestamp (unix s), signature = hex HMAC-SHA256(secret,
method + timestamp + path + query_string + body); query_string includes the leading "?". Signatures expire
after 5 s, so they are built immediately before sending. Keys come only from DELTA_API_KEY / DELTA_API_SECRET.

Smoke test (places one post-only order far from the market on testnet, then cancels it):
    python -m xray.delta_trading --smoke
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx

from . import config


class DeltaError(Exception):
    def __init__(self, status: int, body: str):
        self.status, self.body = status, body
        super().__init__(f"Delta API {status}: {body}" if status else f"Not sent: {body}")


def sign(secret: str, method: str, timestamp: str, path: str, query: str, body: str) -> str:
    return hmac.new(secret.encode(), (method + timestamp + path + query + body).encode(), hashlib.sha256).hexdigest()


class TestnetClient:
    __test__ = False  # not a pytest class

    def __init__(self, key: str, secret: str, base: str = config.TESTNET_API):
        self.key, self.secret, self.base = key, secret, base.rstrip("/")

    @classmethod
    def from_env(cls) -> "TestnetClient":
        try:
            from dotenv import load_dotenv

            load_dotenv(config.ROOT / ".env")
        except ImportError:
            pass
        relay = os.environ.get("DELTA_RELAY_URL")
        if relay:  # orders go through the relay on a whitelisted IP; the key lives there, not here
            if not os.environ.get("RELAY_TOKEN"):
                raise DeltaError(0, "DELTA_RELAY_URL is set but RELAY_TOKEN is missing, so the order was not sent")
            c = cls("", "", os.environ.get("DELTA_TRADING_BASE", config.TESTNET_API))
            c.relay, c.relay_token = relay.rstrip("/"), os.environ["RELAY_TOKEN"]
            return c
        key = os.environ.get("DELTA_API_KEY")
        secret = os.environ.get("DELTA_API_SECRET") or os.environ.get("DELTA_API_KEY_SECRET")
        if not key or not secret:
            raise DeltaError(0, "no Delta testnet API key is set on this server, so the resized order was not sent. Set DELTA_API_KEY and DELTA_API_SECRET to enable it")
        return cls(key, secret, os.environ.get("DELTA_TRADING_BASE", config.TESTNET_API))

    # Seconds to add to the local clock to match Delta's. Signatures expire after 5 s, so a laptop whose
    # clock has drifted gets "expired_signature"; Delta's reply carries its server_time, which we learn from.
    clock_offset = 0
    timeout = 10  # seconds per Delta call
    relay: str | None = None
    relay_token: str | None = None

    def _via_relay(self, method: str, path: str, query: str, payload: str):
        """Send the call to the relay (relay/relay.py), which signs it with the key and forwards it from its
        whitelisted IP. The relay request itself is signed with RELAY_TOKEN; the token is never sent."""
        ts = str(int(time.time()))
        sig = hmac.new(self.relay_token.encode(), (ts + method + path + query + payload).encode(), hashlib.sha256).hexdigest()
        try:
            r = httpx.post(self.relay + "/delta", json={"method": method, "path": path, "query": query, "body": payload},
                           headers={"X-Relay-Ts": ts, "X-Relay-Sig": sig, "User-Agent": config.USER_AGENT},
                           timeout=self.timeout + 5)
        except httpx.HTTPError as e:
            raise DeltaError(0, f"the order relay at {self.relay} did not answer ({type(e).__name__}), so nothing was sent")
        if r.status_code != 200:
            raise DeltaError(0, f"the order relay refused the call ({r.status_code}: {r.text[:200]})")
        out = r.json()
        if out["status"] >= 400:
            raise DeltaError(out["status"], out["body"][:500])
        return json.loads(out["body"]).get("result")

    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        query = ("?" + urlencode(params)) if params else ""
        payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
        if self.relay:
            return self._via_relay(method, path, query, payload)
        for attempt in range(2):
            ts = str(int(time.time()) + TestnetClient.clock_offset)
            headers = {
                "api-key": self.key, "timestamp": ts, "signature": sign(self.secret, method, ts, path, query, payload),
                "User-Agent": config.USER_AGENT, "Content-Type": "application/json",
            }
            r = httpx.request(method, self.base + path + query, content=payload or None, headers=headers, timeout=self.timeout)
            if r.status_code == 401 and attempt == 0 and "expired_signature" in r.text:
                try:
                    server_time = int(r.json()["error"]["context"]["server_time"])
                except (ValueError, KeyError, TypeError):
                    break
                TestnetClient.clock_offset = server_time - int(time.time())
                continue
            break
        if r.status_code >= 400:
            raise DeltaError(r.status_code, r.text[:500])
        return r.json().get("result")

    def place_limit(self, symbol: str, side: str, size: int, limit_price: str, post_only: bool = True,
                    client_order_id: str | None = None):
        body = {"product_symbol": symbol, "size": int(size), "side": side, "order_type": "limit_order",
                "limit_price": str(limit_price), "post_only": post_only}
        if client_order_id:
            body["client_order_id"] = client_order_id[:32]
        return self.request("POST", "/v2/orders", body=body)

    def cancel(self, order_id: int, product_id: int):
        return self.request("DELETE", "/v2/orders", body={"id": int(order_id), "product_id": int(product_id)})

    def open_orders(self) -> list[dict]:
        return self.request("GET", "/v2/orders", params={"states": "open"}) or []

    def sweep_demo_orders(self, max_age_s: int = 60, now: float | None = None) -> list[int]:
        """Cancel this app's demo orders (client_order_id 'xray-<sid>-<unix ts>-..') older than max_age_s.
        Serverless hosts freeze the process after each response, so a timer cannot do this reliably."""
        now = time.time() if now is None else now
        cancelled = []
        for o in self.open_orders():
            parts = (o.get("client_order_id") or "").split("-")
            if len(parts) >= 3 and parts[0] == "xray" and parts[2].isdigit() and now - int(parts[2]) > max_age_s:
                self.cancel(o["id"], o["product_id"])
                cancelled.append(o["id"])
        return cancelled

    def positions(self):
        return self.request("GET", "/v2/positions/margined")


def option_chain(underlying: str, base: str = config.PUBLIC_API) -> list[dict]:
    r = httpx.get(f"{base}/v2/tickers", params={"contract_types": "put_options,call_options",
                                                "underlying_asset_symbols": underlying},
                  headers={"User-Agent": config.USER_AGENT}, timeout=10)
    r.raise_for_status()
    return r.json().get("result", [])


def _expiry(symbol: str) -> datetime:
    d = symbol.split("-")[-1]
    return datetime(2000 + int(d[4:6]), int(d[2:4]), int(d[0:2]), config.EXPIRY_HOUR_UTC, tzinfo=timezone.utc)


def _round_tick(price: float, tick: float) -> str:
    v = max(round(round(price / tick) * tick, 8), tick)
    return f"{v:.8f}".rstrip("0").rstrip(".")


def resized_copy_orders(template: dict, amount: float, fraction: float, chain: list[dict],
                        now: datetime | None = None) -> list[dict]:
    """Today's version of the strategy's strangle at the resized size: soonest expiry still open, listed strikes
    nearest the template distances, contracts = amount*fraction*size_mult / (spot*contract_value)."""
    now = now or datetime.now(timezone.utc)
    live = [t for t in chain if _expiry(t["symbol"]) > now and t.get("mark_price")]
    if not live:
        raise DeltaError(0, "no open option expiries in the chain")
    exp = min(_expiry(t["symbol"]) for t in live)
    live = [t for t in live if _expiry(t["symbol"]) == exp]
    spot = float(next(t.get("spot_price") or t["greeks"]["spot"] for t in live))
    orders = []
    for typ, dist in (("put_options", template["put_dist_pct"]), ("call_options", template["call_dist_pct"])):
        legs = [t for t in live if t["contract_type"] == typ]
        target = spot * (1 + dist / 100)
        t = min(legs, key=lambda x: abs(float(x["strike_price"]) - target))
        cv = float(t.get("contract_value") or 0.001)
        size = max(1, math.floor(amount * fraction * template["size_mult"] / (spot * cv)))
        orders.append({"symbol": t["symbol"], "product_id": t.get("product_id"), "side": "sell", "size": size,
                       "limit_price": _round_tick(float(t["mark_price"]), float(t.get("tick_size") or 0.1)),
                       "mark_price": float(t["mark_price"]), "strike": float(t["strike_price"]),
                       "expiry": exp.isoformat(), "spot": spot,
                       "notional_usd": round(size * cv * spot, 2)})
    return orders


def _smoke() -> None:
    c = TestnetClient.from_env()
    chain = option_chain("BTC", base=c.base)
    o = resized_copy_orders({"put_dist_pct": -0.4, "call_dist_pct": 0.4, "size_mult": 1.0}, 50, 1.0, chain)[0]
    far = _round_tick(o["mark_price"] * 3, 0.5)  # sell far above mark: post-only, will not fill
    placed = c.place_limit(o["symbol"], "sell", 1, far, post_only=True, client_order_id=f"xray-smoke-{int(time.time())}")
    print("placed", placed.get("id"), placed.get("product_symbol"), placed.get("state"))
    print("cancelled", c.cancel(placed["id"], placed["product_id"]).get("state"))


if __name__ == "__main__":
    if "--smoke" in sys.argv:
        _smoke()
