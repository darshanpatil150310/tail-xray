import httpx
import pytest
import respx

from xray import config, delta_public

CANDLE_URL = f"{config.PUBLIC_API}/v2/history/candles"


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")


def _candle_response(request):
    start = int(request.url.params["start"])
    end = int(request.url.params["end"])
    # Delta returns newest first; end treated as inclusive to exercise de-duplication
    rows = [
        {"time": t, "open": 1, "high": 2, "low": 0.5, "close": 1.5}
        for t in range(start, end + 1, 60)
    ]
    return httpx.Response(200, json={"success": True, "result": rows[::-1]})


@respx.mock
def test_candles_paginates_over_2000():
    route = respx.get(CANDLE_URL).mock(side_effect=_candle_response)
    start = 1_700_000_000 - (1_700_000_000 % 86400)
    df = delta_public.candles("BTCUSD", "1m", start, start + 3 * 86400)
    assert route.call_count == 3
    assert len(df) == 4320
    assert df.time.is_monotonic_increasing
    assert df.time.is_unique


@respx.mock
def test_cache_hit_makes_no_request():
    route = respx.get(f"{config.PUBLIC_CDN}/v2/strategies").mock(
        return_value=httpx.Response(200, json={"result": [{"id": 1}]})
    )
    assert delta_public.list_strategies() == [{"id": 1}]
    assert delta_public.list_strategies() == [{"id": 1}]
    assert route.call_count == 1


@respx.mock
def test_429_retries_after_reset_header(monkeypatch):
    monkeypatch.setattr(delta_public.time, "sleep", lambda s: None)
    route = respx.get(f"{config.PUBLIC_CDN}/v2/strategies/trades").mock(
        side_effect=[
            httpx.Response(429, headers={"X-RATE-LIMIT-RESET": "10"}),
            httpx.Response(200, json={"meta": {"roi": "1"}, "result": []}),
        ]
    )
    assert delta_public.strategy_trades(9, cache=False)["meta"] == {"roi": "1"}
    assert route.call_count == 2


@respx.mock
def test_retries_dropped_connection_and_5xx(monkeypatch):
    monkeypatch.setattr(delta_public.time, "sleep", lambda s: None)
    route = respx.get(f"{config.PUBLIC_CDN}/v2/strategies").mock(
        side_effect=[
            httpx.RemoteProtocolError("Server disconnected without sending a response."),
            httpx.Response(502),
            httpx.Response(200, json={"result": [{"id": 9}]}),
        ]
    )
    assert delta_public.list_strategies(cache=False) == [{"id": 9}]
    assert route.call_count == 3
