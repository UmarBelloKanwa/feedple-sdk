from fastapi import FastAPI
from sqlalchemy import Engine, text

from .router import router
from feedple_sdk.core.policy import Identity, PolicyEngine
from feedple_sdk.core.compiler import SQLCompiler


class Feedple:
    def __init__(self, *, app: FastAPI, db: Engine, identity: Identity):
        self.app = app
        self.db = db
        self.identity = identity

        self._verify_db_connection()

        self.app.state.feedple = self
        self.app.include_router(router)

    def _verify_db_connection(self) -> None:
        try:
            with self.db.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as e:
            raise ConnectionError(f"Feedple SDK could not connect to the database: {e}")

    def _build_compiler(self) -> SQLCompiler:
        policy = PolicyEngine(self.identity)
        return SQLCompiler(policy)