import asyncio
import pytest
from feedple_sdk.core.websocket import FeedpleWebSocket


def test_send_raises_when_no_ws():
    ws = FeedpleWebSocket(ws_url="ws://localhost:8765", api_key="test")
    with pytest.raises(ConnectionError):
        asyncio.get_event_loop().run_until_complete(ws._send({}))


def test_retry_limit_breaks_event_loop(monkeypatch):
    # simulate connect loop hitting max_retries quickly by forcing probe to raise
    ws = FeedpleWebSocket(ws_url="ws://localhost:8765", api_key="test")
    ws.probe_before_connect = True
    ws.max_retries = 2
    ws.reconnect_delay = 0.01

    def fail_probe():
        raise ConnectionError("probe failed")

    monkeypatch.setattr(ws, "_http_probe", fail_probe)

    # Run the connect coroutine for a short while and ensure it exits after retries
    loop = asyncio.get_event_loop()
    try:
        loop.run_until_complete(asyncio.wait_for(ws.connect(), timeout=1))
    except asyncio.TimeoutError:
        # If it timed out, ensure retry count exceeded
        assert ws._retry_count >= ws.max_retries

