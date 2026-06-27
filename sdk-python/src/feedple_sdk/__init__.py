import asyncio
import threading
from sqlalchemy import Engine, text
from typing import Optional
from .core.schema_services import get_schema, _generate_schema_hash
from .core.policy import Identity, PolicyEngine
from .core.compiler import SQLCompiler
from .core.ir_builder import build_query_from_ir
from .core.websocket import FeedpleWebSocket
from .core.request import FEEDPLE_WS_URL
import logging
import time

logger = logging.getLogger("feedple_sdk")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

class FeedpleSDK:
    def __init__(
        self,
        *,
        api_key: str,
        db: Engine,
        identity: Identity,
        auto_sync: bool = True,
        sync_interval: int = 60,
        # connection options
        reconnect_enabled: bool = True,
        max_retries: Optional[int] = None,
        probe_before_connect: bool = False,
    ) -> None:
        if not api_key:
            raise ValueError(
                "api_key is required. Please provide a valid Feedple API key."
            )
        self.api_key = api_key
        self.db = db
        self.identity = identity
        self.sync_interval = sync_interval

        self._previous_hash: Optional[str] = None
        self._loop = asyncio.new_event_loop()

        logger.info("Feedple: initializing SDK...")

        self._ws = FeedpleWebSocket(
            ws_url=FEEDPLE_WS_URL,
            api_key=api_key,
        )
        # apply connection options
        self._ws.reconnect_enabled = reconnect_enabled
        self._ws.max_retries = max_retries
        self._ws.probe_before_connect = probe_before_connect
        self._ws.on_ir_request(self._execute_ir)
        logger.info("Feedple: WebSocket client configured")

        self._verify_db_connection()

        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="feedple-worker",
        )
        self._thread.start()
        logger.info("Feedple: background worker thread started")

        if auto_sync:
            logger.info(f"Feedple: auto-sync enabled (interval: {self.sync_interval}s)")

        logger.info("Feedple: SDK initialized successfully")

    def _run_loop(self) -> None:
        logger.info("Feedple: event loop running")
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._main())
        logger.info("Feedple: event loop stopped")

    async def _main(self) -> None:
        logger.info("Feedple: starting WebSocket and sync worker...")
        await asyncio.gather(
            self._ws.connect(),
            self._sync_worker(),
        )

    def _verify_db_connection(self) -> None:
        logger.info("Feedple: verifying database connection...")
        try:
            with self.db.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("Feedple: database connection verified")
        except Exception as e:
            raise ConnectionError(f"Feedple SDK could not connect to the database: {e}")

    async def sync_schema(self) -> None:
        logger.info("Feedple: inspecting database schema...")

        # run get_schema in thread executor so it doesn't block the event loop
        # this keeps the WebSocket heartbeat running during inspection
        loop = asyncio.get_event_loop()
        schema = await loop.run_in_executor(
            None,
            lambda: get_schema(db=self.db, identity=self.identity)
        )

        logger.info(f"Feedple: schema inspected ({len(schema)} tables found)")

        # check hash before sending
        new_hash = _generate_schema_hash(schema)
        
        if self._previous_hash and self._previous_hash == new_hash:
            logger.info("Feedple: schema unchanged, skipping sync")
            return # If nothing changed, return empty (None)


        logger.info("Feedple: sending schema via WebSocket...")
        await self._ws.send_schema(schema)
        self._previous_hash = new_hash  # store after successful send
        logger.info("Feedple: schema sent successfully")

    async def _sync_worker(self) -> None:
        logger.info("Feedple: sync worker started, waiting for WebSocket authentication...")

        while True:
            try:
                # wait for auth on every iteration, covers first connect and every reconnect
                await self._ws.wait_until_authenticated(timeout=30)
                logger.info("Feedple: sync worker authenticated, running sync...")
                await self.sync_schema()
            except asyncio.TimeoutError:
                logger.warning("Feedple: timed out waiting for WebSocket authentication, retrying...")
                continue
            except Exception as e:
                logger.warning(f"Feedple: schema sync failed: {e}")
                self._ws._auth_event.clear()  # force re-auth wait on next iteration
                continue

            logger.info(f"Feedple: next sync in {self.sync_interval}s")
            await asyncio.sleep(self.sync_interval)

    def _build_compiler(self) -> SQLCompiler:
        policy = PolicyEngine(self.identity)
        return SQLCompiler(policy) # Only use for when there is direct use of SQL codes

    async def _execute_ir(self, ir: dict) -> dict:
        logger.info(f"Feedple: validating IR request...")
        
        policy = PolicyEngine(self.identity)
        policy.validate_ir_access(ir=ir)
        
        logger.info(f"Feedple: executing IR request...")
        stmt = build_query_from_ir(ir=ir)

        logger.info(f"Feedple: executing query against database...")
        start = time.time()

        with self.db.connect() as conn:
            result = conn.execute(stmt)  # passing the Select object directly — params stay bound, never stringified
            rows = [dict(r._mapping) for r in result]

        duration = int((time.time() - start) * 1000)
        logger.info(f"Feedple: IR executed ({len(rows)} rows, {duration}ms)")

        return {
            "rows": rows,
            "count": len(rows),
            "duration_ms": duration,
        }
    
    def stop(self) -> None:
        logger.info("Feedple: stopping SDK...")
        self._ws.stop()
        self._loop.call_soon_threadsafe(self._loop.stop)
        logger.info("Feedple: SDK stopped")