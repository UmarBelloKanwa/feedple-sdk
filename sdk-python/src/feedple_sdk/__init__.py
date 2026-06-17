import threading
from sqlalchemy import Engine, text
from typing import Optional
from .core.schema_services import send_schema_to_api, get_schema
from feedple_sdk.core.policy import Identity
import logging

logger = logging.getLogger("feedple_sdk")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

class FeedpleSDK:
    def __init__(
            self, api_key: str, 
            db: Engine, 
            identity: Identity,
            auto_sync: bool = True,
            sync_interval: int = 60,  # seconds
        ) -> None:
        self.api_key = api_key
        self.db = db
        self.identity = identity
        self.sync_interval = sync_interval

        self._previous_hash: Optional[str] = None
        self._stop_event = threading.Event()

        self._verify_db_connection()
        
        if auto_sync:
            self._start_sync_worker()
    
    def _verify_db_connection(self) -> None:
      logger.info("Feedple: verifying database connection...")
      try:
          with self.db.connect() as conn:
              conn.execute(text("SELECT 1"))
          logger.info("Feedple: database connection verified")
      except Exception as e:
          raise ConnectionError(f"Feedple SDK could not connect to the database: {e}")
      
    def sync_schema(self):
        """Manually trigger a schema sync. Also called by the background worker."""
        logger.info("Feedple: inspecting database schema...")
        schema = get_schema(db=self.db, identity=self.identity)
        logger.info(f"Feedple: schema inspected ({len(schema)} tables found)")
        
        logger.info("Feedple: syncing schema to Feedple API...")
        result = send_schema_to_api(
            schema=schema,
            api_key=self.api_key,
            previous_hash=self._previous_hash,
        )

        if result["status"] == "skipped":
            logger.info("Feedple: schema unchanged, sync skipped")
        elif result["status"] == "success":
            self._previous_hash = result["schema_hash"]
            logger.info("Feedple: schema synced successfully")

        return result 
        
    
    def _sync_worker(self) -> None:
        # wait before first sync so startup completes first
        self._stop_event.wait(5)
        
        while not self._stop_event.is_set():
            try:
                self.sync_schema()
            except Exception as e:
                logger.warning(f"Feedple schema sync failed: {e}")  # never crash the background thread
            self._stop_event.wait(self.sync_interval)
    
    def _start_sync_worker(self) -> None:
        logger.info(f"Feedple: starting schema sync worker (interval: {self.sync_interval}s)")
        thread = threading.Thread(
            target=self._sync_worker,
            daemon=True,  # dies when main process exits, no cleanup needed
            name="feedple-schema-sync",
        )
        thread.start()
        logger.info("Feedple: schema sync worker started")
    
    def stop(self) -> None:
        """Call this on app shutdown to stop the sync worker cleanly."""
        logger.info("Feedple: stopping schema sync worker...")
        self._stop_event.set()
        logger.info("Feedple: schema sync worker stopped")