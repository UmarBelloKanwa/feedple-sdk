from fastapi import FastAPI
from sqlalchemy import Engine

from .router import router
from feedple_sdk.core.policy import Identity, PolicyEngine
from feedple_sdk.core.compiler import SQLCompiler

class Feedple:
    def __init__(self, *, app: FastAPI, db: Engine, identity: Identity):
        self.app = app
        self.db = db
        self.identity = identity

        self.app.state.feedple = self
        self.app.include_router(router)

    def _build_compiler(self) -> SQLCompiler:
        policy = PolicyEngine(self.identity)
        return SQLCompiler(policy)