import websockets
import asyncio
import json
import uuid
import time
import logging
from typing import Dict, Optional, Callable
from .schema_services import _generate_schema_hash
from uuid import UUID

logger = logging.getLogger("feedple_sdk")

PING_INTERVAL = 30       # seconds
PONG_TIMEOUT = 10        # seconds
RECONNECT_DELAY = 5      # seconds
MAX_RECONNECT_DELAY = 60 # seconds


class FeedpleWebSocket:
    def __init__(self, ws_url: str, api_key: str):
        self.ws_url = ws_url
        self.api_key = api_key
        self.session_id: Optional[str] = None
        self._ws = None
        self._pending: Dict[str, asyncio.Future] = {}  # id → Future for correlation
        self._ir_handler: Optional[Callable] = None
        self._stop = asyncio.Event()
        # Set when the connection has been authenticated and session_id is available
        self._auth_event = asyncio.Event()
        # reconnect configuration
        self.reconnect_enabled = True
        self.max_retries: Optional[int] = None
        self._retry_count = 0
        # whether to run an HTTP probe before attempting websocket connect
        self.probe_before_connect = False
        # reconnect timing (seconds)
        self.reconnect_delay = RECONNECT_DELAY

    def on_ir_request(self, handler: Callable):
        """Register handler for incoming IR execution requests."""
        self._ir_handler = handler

    def _make_message(self, type_: str, payload: dict) -> dict:
        return {
            "id": str(uuid.uuid4()),
            "type": type_,
            "payload": payload,
            "ts": int(time.time() * 1000),
            "session_id": self.session_id,
        }

    async def _send(self, message: dict):
        if not self._ws:
            self._auth_event.clear()
            raise ConnectionError("WebSocket is not connected")

        try:
            await self._ws.send(
                json.dumps(
                    message,
                    default=lambda o: str(o) if isinstance(o, UUID) else o
                )
            )
        except websockets.exceptions.ConnectionClosed as e:
            self._auth_event.clear()  # immediately block any further sends
            raise ConnectionError(f"WebSocket is closed: {e}")

    async def _authenticate(self):
        msg = self._make_message("auth.request", {
            "api_key": self.api_key,
            "session_id": self.session_id,
            "sdk_version": "0.1.0",
        })
        await self._send(msg)

        response = json.loads(await self._ws.recv())

        if response["type"] == "auth.error":
            raise PermissionError(f"Auth failed: {response['payload']['reason']}")

        self.session_id = response["payload"]["session_id"]
        logger.info(f"Feedple: WebSocket authenticated (session: {self.session_id})")
        # signal authentication to any waiters
        self._auth_event.set()

    async def _heartbeat(self):
        while not self._stop.is_set():
            await asyncio.sleep(PING_INTERVAL)
            ping = self._make_message("ping", {})
            await self._send(ping)

    async def _listen(self):
        async for raw in self._ws:
            message = json.loads(raw)
            type_ = message["type"]

            if type_ == "pong":
                continue

            if type_ == "ping":
                await self._send(self._make_message("pong", {}))
                continue

            if type_ == "ir.request":
                asyncio.create_task(self._handle_ir(message))
                continue

            # resolve pending correlation
            msg_id = message["payload"].get("request_id") or message["id"]
            if msg_id in self._pending:
                self._pending[msg_id].set_result(message)

    async def _handle_ir(self, message: dict):
        request_id = message["payload"]["request_id"]

        # ack immediately
        await self._send(self._make_message("ir.ack", {"request_id": request_id}))

        try:
            if not self._ir_handler:
                raise RuntimeError("No IR handler registered")

            result = await self._ir_handler(message["payload"]["ir"])

            await self._send(self._make_message("ir.result", {
                "request_id": request_id,
                "rows": result["rows"],
                "count": result["count"],
                "duration_ms": result["duration_ms"],
            }))

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            logger.error(f"Feedple: IR execution failed (request_id={request_id}):\n{tb}")

            await self._send(self._make_message("ir.error", {
                "request_id": request_id,
                "reason": str(e),
                "code": "EXECUTION_ERROR",
            }))

    async def send_schema(self, schema: dict, chunk_size: int = 10):
        await self._auth_event.wait()

        tables = list(schema.items())
        total = len(tables)

        await self._send(self._make_message("schema.started", {"table_count": total}))
        
        # chunk schema into groups of tables
        chunks = [dict(tables[i:i + chunk_size]) for i in range(0, total, chunk_size)]
        schema_hash = _generate_schema_hash(schema)

        for i, chunk in enumerate(chunks):
            for j, table in enumerate(chunk.keys()):
                processed = i * chunk_size + j + 1
                await self._send(self._make_message("schema.progress", {
                    "table": table,
                    "processed": processed,
                    "total": total,
                    "percent": int((processed / total) * 100),
                }))

            await self._send(self._make_message("schema.data", {
                "chunk_index": i,
                "chunk_total": len(chunks),
                "data": chunk,
                "schema_hash": schema_hash,
            }))

        await self._send(self._make_message("schema.completed", {
            "schema_hash": schema_hash,
            "table_count": total,
        }))

    async def connect(self):
        delay = self.reconnect_delay

        while not self._stop.is_set():
            # optional HTTP probe to get clearer failure response bodies before WS handshake
            if self.probe_before_connect:
                try:
                    await asyncio.get_event_loop().run_in_executor(None, self._http_probe)
                except Exception as e:
                    logger.warning(f"Feedple: pre-connect probe failed: {e}")
                    # treat probe failure as a retryable connect failure
                    self._retry_count += 1
                    if self.max_retries is not None and self._retry_count >= self.max_retries:
                        logger.error(f"Feedple: reached max reconnect attempts ({self.max_retries}) due to probe failures, giving up")
                        break
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, MAX_RECONNECT_DELAY)
                    continue

            try:
                async with websockets.connect(self.ws_url) as ws:
                    self._ws = ws
                    delay = RECONNECT_DELAY  # reset on success
                    self._retry_count = 0
                    # reset delay back to configured base
                    delay = self.reconnect_delay

                    await self._authenticate()
                    await asyncio.gather(
                        self._heartbeat(),
                        self._listen(),
                    )

                # when the context manager exits normally, clear the reference
                self._ws = None

            except PermissionError as e:
                logger.error(f"Feedple: auth failed, not reconnecting: {e}")
                break
            except Exception as e:
                # Detect server rejection (e.g., HTTP 403) without importing deprecated symbols.
                # Some websocket implementations raise exceptions with a `status_code` attribute
                # or with class name 'InvalidStatusCode'. Fall back to string matching.
                status = getattr(e, "status_code", None)
                is_rejected = False
                if status is not None and isinstance(status, int) and status >= 400:
                    is_rejected = True
                elif e.__class__.__name__ == "InvalidStatusCode":
                    is_rejected = True
                elif "403" in str(e):
                    is_rejected = True

                if is_rejected:
                    logger.warning(f"Feedple: connection lost: server rejected WebSocket connection: {e}, reconnecting in {delay}s")
                else:
                    logger.warning(f"Feedple: connection lost: {e}, reconnecting in {delay}s")

                await asyncio.sleep(delay)
                # increment retry count and enforce limit if set
                self._retry_count += 1
                if self.max_retries is not None and self._retry_count >= self.max_retries:
                    logger.error(f"Feedple: reached max reconnect attempts ({self.max_retries}), giving up")
                    break
                delay = min(delay * 2, MAX_RECONNECT_DELAY)
            finally:
                self._ws = None
                try:
                    self._auth_event.clear()
                except Exception:
                    self._auth_event = asyncio.Event()

    async def wait_until_authenticated(self, timeout: Optional[float] = None):
        """Wait until the websocket is authenticated (session received).

        If a timeout is provided and authentication does not occur in time,
        asyncio.TimeoutError is raised.
        """
        if timeout is None:
            await self._auth_event.wait()
        else:
            await asyncio.wait_for(self._auth_event.wait(), timeout)

    def _http_probe(self, timeout: int = 5):
        """Synchronous HTTP probe converted from the ws_url to http(s) to surface clearer server responses.

        This is a best-effort helper: some servers won't return useful info on HTTP GET to WS path,
        but many will return a 403 body that helps diagnosing auth problems.
        """
        # convert ws:// or wss:// to http:// or https://
        import urllib.request
        from urllib.error import HTTPError, URLError

        if self.ws_url.startswith("wss://"):
            url = "https://" + self.ws_url[6:]
        elif self.ws_url.startswith("ws://"):
            url = "http://" + self.ws_url[5:]
        else:
            url = self.ws_url

        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                # OK status; nothing to do
                return
        except HTTPError as e:
            # re-raise with body included for logging in async connect
            body = e.read().decode("utf-8", errors="ignore")
            raise ConnectionError(f"HTTP probe failed: {e.code}: {body}")
        except URLError as e:
            raise ConnectionError(f"HTTP probe network error: {e}")

    def stop(self):
        self._stop.set()