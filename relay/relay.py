"""Tail X-ray order relay: the one piece that must run on a fixed, whitelisted Indian IP.

Delta requires every API key with trading permission to list the IPs it may be used from, and only Indian IPs
can be listed. The web app runs on Vercel, whose outbound IP changes on every request, so it sends its order
calls here instead. This relay holds the Delta testnet key, signs each call and forwards it to Delta.

Runs on plain Python 3.9+ (standard library only), e.g. a free Oracle Cloud VM in Mumbai or Hyderabad with a
reserved public IP, or a laptop whose IP is whitelisted.

    export DELTA_API_KEY=...  DELTA_API_SECRET=...  RELAY_TOKEN=<long random string>
    python3 relay.py            # listens on 0.0.0.0:8787

The web app needs DELTA_RELAY_URL=http://<this machine>:8787 and the same RELAY_TOKEN.
Each request from the app is signed with RELAY_TOKEN (HMAC-SHA256 over timestamp + method + path + query + body,
valid for 30 s), so the token itself never travels. Only order, position and product paths are forwarded.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DELTA = os.environ.get("DELTA_TRADING_BASE", "https://cdn-ind.testnet.deltaex.org").rstrip("/")
KEY = os.environ.get("DELTA_API_KEY", "")
SECRET = os.environ.get("DELTA_API_SECRET") or os.environ.get("DELTA_API_KEY_SECRET", "")
TOKEN = os.environ.get("RELAY_TOKEN", "")
ALLOWED = {("POST", "/v2/orders"), ("DELETE", "/v2/orders"), ("GET", "/v2/orders"), ("GET", "/v2/positions/margined"),
           ("GET", "/v2/positions"), ("GET", "/v2/wallet/balances")}
MAX_SKEW_S = 30
_clock = [0]  # seconds to add to this machine's clock to match Delta's


def relay_signature(token: str, ts: str, method: str, path: str, query: str, body: str) -> str:
    return hmac.new(token.encode(), (ts + method + path + query + body).encode(), hashlib.sha256).hexdigest()


def delta_call(method: str, path: str, query: str, body: str) -> tuple[int, str]:
    for attempt in range(2):
        ts = str(int(time.time()) + _clock[0])
        sig = hmac.new(SECRET.encode(), (method + ts + path + query + body).encode(), hashlib.sha256).hexdigest()
        req = urllib.request.Request(DELTA + path + query, data=body.encode() or None, method=method, headers={
            "api-key": KEY, "timestamp": ts, "signature": sig, "User-Agent": "tailxray-relay",
            "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            text = e.read().decode()
            if e.code == 401 and attempt == 0 and "expired_signature" in text:
                try:
                    _clock[0] = int(json.loads(text)["error"]["context"]["server_time"]) - int(time.time())
                    continue
                except (ValueError, KeyError, TypeError):
                    pass
            return e.code, text
    return 500, '{"error":"relay retry failed"}'


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, obj: dict):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True, "key_set": bool(KEY and SECRET), "token_set": bool(TOKEN)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/delta":
            return self._send(404, {"error": "not found"})
        raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 65536)).decode()
        try:
            msg = json.loads(raw)
            method, path, query, body = msg["method"], msg["path"], msg.get("query", ""), msg.get("body", "")
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "bad request"})
        ts = self.headers.get("X-Relay-Ts", "")
        good = relay_signature(TOKEN, ts, method, path, query, body)
        if not TOKEN or not ts.isdigit() or abs(time.time() - int(ts)) > MAX_SKEW_S \
                or not hmac.compare_digest(self.headers.get("X-Relay-Sig", ""), good):
            return self._send(401, {"error": "relay signature invalid"})
        if (method, path) not in ALLOWED:
            return self._send(403, {"error": f"{method} {path} is not relayed"})
        if not KEY or not SECRET:
            return self._send(503, {"error": "relay has no Delta key"})
        status, text = delta_call(method, path, query, body)
        self._send(200, {"status": status, "body": text})

    def log_message(self, fmt, *args):  # one short line per call, never the body
        print(f"{self.address_string()} {self.command} {self.path} {args[1] if len(args) > 1 else ''}")


if __name__ == "__main__":
    port = int(os.environ.get("RELAY_PORT", "8787"))
    print(f"Tail X-ray relay on :{port} -> {DELTA} (key set: {bool(KEY and SECRET)}, token set: {bool(TOKEN)})")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
