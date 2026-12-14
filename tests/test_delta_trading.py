import json
import time
from datetime import datetime, timezone

import httpx
import pytest
import respx

from xray.delta_trading import DeltaError, TestnetClient, resized_copy_orders, sign

BASE = "https://cdn-ind.testnet.deltaex.org"


def test_sign_matches_docs_example():
    # docs' signature-data example: method + timestamp + path + query (with leading ?) + body
    assert sign("test-secret", "GET", "1542110948", "/v2/orders", "?product_id=1&state=open", "") == \
        "0d782b80c7da29f8316fb50c2bf9caf1fdf95a7036e3d2e9b6c2f232d87f9cd5"


@respx.mock
def test_request_headers_fresh_and_signed():
    route = respx.post(f"{BASE}/v2/orders").mock(return_value=httpx.Response(200, json={"success": True, "result": {"id": 7}}))
    c = TestnetClient("k", "s", base=BASE)
    before = int(time.time())
    out = c.place_limit("P-BTC-45000-161226", "sell", 3, "120.5", client_order_id="x1")
    req = route.calls[0].request
    ts = int(req.headers["timestamp"])
    assert before - 1 <= ts <= int(time.time()) + 1
    body = req.content.decode()
    assert req.headers["signature"] == sign("s", "POST", req.headers["timestamp"], "/v2/orders", "", body)
    assert req.headers["api-key"] == "k" and req.headers["User-Agent"]
    sent = json.loads(body)
    assert sent == {"product_symbol": "P-BTC-45000-161226", "size": 3, "side": "sell", "order_type": "limit_order",
                    "limit_price": "120.5", "post_only": True, "client_order_id": "x1"}
    assert out == {"id": 7}


@respx.mock
def test_error_surfaces_delta_message():
    respx.post(f"{BASE}/v2/orders").mock(return_value=httpx.Response(
        401, json={"success": False, "error": {"code": "ip_not_whitelisted_for_api_key"}}))
    with pytest.raises(DeltaError) as e:
        TestnetClient("k", "s", base=BASE).place_limit("P-BTC-45000-161226", "sell", 1, "1")
    assert e.value.status == 401 and "ip_not_whitelisted_for_api_key" in str(e.value)


def _chain():
    now_exp = "161226"
    rows = []
    for k in range(45000, 48001, 200):
        for cp, typ in (("P", "put_options"), ("C", "call_options")):
            rows.append({"symbol": f"{cp}-BTC-{k}-{now_exp}", "strike_price": str(k), "contract_type": typ,
                         "mark_price": "100.37", "tick_size": "0.1", "contract_value": "0.001",
                         "product_id": k, "spot_price": "46300"})
    rows.append({"symbol": "P-BTC-46200-251226", "strike_price": "46200", "contract_type": "put_options",
                 "mark_price": "900", "tick_size": "0.1", "contract_value": "0.001", "product_id": 1, "spot_price": "46300"})
    return rows


def test_resized_orders_pick_nearest_daily_strikes_and_scale():
    t = {"put_dist_pct": -0.4, "call_dist_pct": 0.4, "size_mult": 12.5}
    now = datetime(2026, 12, 15, 20, tzinfo=timezone.utc)  # after today's 12:00 expiry -> next day's
    full = resized_copy_orders(t, 500, 1.0, _chain(), now)
    half = resized_copy_orders(t, 500, 0.5, _chain(), now)
    assert [o["symbol"] for o in full] == ["P-BTC-46200-161226", "C-BTC-46400-161226"]
    assert all(o["side"] == "sell" and o["limit_price"] == "100.4" for o in full)
    # contracts = floor(amount * fraction * size_mult / (spot * contract_value)) = floor(6250/46.3) = 134
    assert full[0]["size"] == 134 and half[0]["size"] == 67


def test_resized_orders_minimum_one_contract():
    t = {"put_dist_pct": -0.4, "call_dist_pct": 0.4, "size_mult": 12.5}
    out = resized_copy_orders(t, 1, 0.05, _chain(), datetime(2026, 12, 15, 20, tzinfo=timezone.utc))
    assert out[0]["size"] == 1


@respx.mock
def test_sweep_cancels_only_our_old_demo_orders():
    now = 1_800_000_000
    open_orders = [
        {"id": 1, "product_id": 11, "client_order_id": f"xray-9-{now - 120}-P"},   # ours, old -> cancel
        {"id": 2, "product_id": 12, "client_order_id": f"xray-9-{now - 10}-C"},    # ours, fresh -> keep
        {"id": 3, "product_id": 13, "client_order_id": "manual-order"},           # not ours -> keep
        {"id": 4, "product_id": 14, "client_order_id": None},
    ]
    respx.get(f"{BASE}/v2/orders").mock(return_value=httpx.Response(200, json={"result": open_orders}))
    cancel = respx.delete(f"{BASE}/v2/orders").mock(return_value=httpx.Response(200, json={"result": {}}))
    c = TestnetClient("k", "s", base=BASE)
    assert c.sweep_demo_orders(max_age_s=60, now=now) == [1]
    assert cancel.call_count == 1
    assert json.loads(cancel.calls[0].request.content) == {"id": 1, "product_id": 11}
