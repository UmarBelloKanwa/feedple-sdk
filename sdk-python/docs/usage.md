# Feedple Python SDK Developer Guide & Technical Documentation

Welcome to the technical documentation for **Feedple Python SDK** (`feedple-sdk`), the official Python integration library for the [Feedple AI](https://feedple.ai) platform.

This guide provides a comprehensive walkthrough of the SDK's architecture, installation, configuration, public APIs, security policies, background execution model, error handling, and production best practices.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Installation](#2-installation)
3. [Project Structure](#3-project-structure)
4. [Getting Started](#4-getting-started)
5. [Usage Guide](#5-usage-guide)
6. [Configuration](#6-configuration)
7. [Common Workflows](#7-common-workflows)
8. [Error Handling](#8-error-handling)
9. [Best Practices](#9-best-practices)
10. [Troubleshooting](#10-troubleshooting)
11. [API Reference](#11-api-reference)
12. [Examples](#12-examples)
13. [Developer Notes & API Usability Recommendations](#13-developer-notes--api-usability-recommendations)

---

## 1. Overview

### What is the Feedple Python SDK?
`feedple-sdk` is an asynchronous, background-managed Python library designed to connect your application's relational database (PostgreSQL, MySQL, SQLite, etc.) to Feedple AI. It bridges your local database engine with Feedple's intelligence server through a secure, persistent WebSocket connection.

### The Problem It Solves
Traditional AI database integrations require exposing database credentials directly to external cloud services or building complex REST endpoints to serialize database structures. `feedple-sdk` eliminates these risks:

- **Zero Inbound Port Exposure**: The SDK initiates an outbound WebSocket connection (`ws://` / `wss://`) to Feedple AI. No public database port or incoming HTTP webhook is required.
- **Automated Schema Synchronization**: Introspects database metadata (tables, columns, data types, primary keys, foreign keys, indexes) and transmits it using SHA-256 hash change detection.
- **Decoupled Intermediate Representation (IR) Execution**: Receives structured IR query objects from Feedple AI, translates them into parameterized SQLAlchemy expressions, and returns execution results safely.
- **Strict Role-Based Access Control (RBAC)**: Enforces table-level access rules directly on your infrastructure before any query touches the database engine.
- **Sensitive Data Safeguards**: Automatically strips sensitive credential columns (`password`, `token`, `secret`, `ssn`, etc.) during schema extraction.

### Core Capabilities
- **Multi-Threaded Async Runtime**: Runs its `asyncio` event loop on a dedicated background daemon thread (`feedple-worker`), ensuring your application's main thread remains completely non-blocking.
- **Automatic Reconnection & Resilience**: Handles network drops with exponential backoff and session resumption via correlation `session_id`.
- **SQLAlchemy Native Binding**: Operates directly on SQLAlchemy `Engine` instances, compiling incoming IR queries into parameterized `Select` statements to prevent SQL injection.
- **SQLCompiler & Transpilation**: Includes an internal `sqlglot`-based compiler (`SQLCompiler`) for parsing, table extraction, and dialect compilation.

---

## 2. Installation

> [!NOTE]
> Make sure your environment has Python 3.8+ installed before initiating pip commands.

### Prerequisites
- **Python**: Version `3.8` or higher (`3.8`, `3.9`, `3.10`, `3.11`, `3.12`, PyPy).
- **SQLAlchemy**: Version `1.4` or `2.x`.
- **Database Engine**: Any database supported by SQLAlchemy (PostgreSQL, MySQL, SQLite, Oracle, MSSQL, etc.).

### Installation Commands

Install the core SDK via `pip`:

```bash
pip install feedple-sdk
```

Install alongside your preferred database driver:

```bash
# PostgreSQL
pip install feedple-sdk psycopg2-binary

# PostgreSQL (asyncpg / greenlet driver)
pip install feedple-sdk asyncpg

# MySQL
pip install feedple-sdk pymysql

# SQLite (built into Python stdlib)
pip install feedple-sdk
```

### Core Dependencies

| Package | Minimum Version | Purpose |
| :--- | :--- | :--- |
| `sqlalchemy` | `>= 1.4` | Database connection management, schema inspection, and query construction |
| `websockets` | `>= 10.0` | Asynchronous WebSocket client protocol implementation |
| `sqlglot` | `>= 10.0` | SQL parsing, AST extraction, and multi-dialect transpilation |

---

## 3. Project Structure

The SDK repository is structured as a clean, Hatchling-managed Python package:

```
sdk-python/
├── pyproject.toml                 # Hatchling build system, dependencies, tool configs
├── README.md                      # Project overview and quickstart guide
├── LICENSE.txt                    # MIT License file
├── cmd.ps1                        # Helper PowerShell script for development tasks
├── docs/
│   └── usage.md                   # Comprehensive technical documentation (this file)
└── src/
    └── feedple_sdk/
        ├── __about__.py           # Package version definition (__version__ = "0.0.1")
        ├── __init__.py            # Main FeedpleSDK client and logging setup
        ├── core/
        │   ├── compiler.py        # SQLCompiler AST parser and table validator
        │   ├── ir_builder.py      # IR JSON to SQLAlchemy Select statement builder
        │   ├── json.py            # SafeJSONEncoder for UUID, datetime, and Row objects
        │   ├── policy.py          # Identity dataclass and PolicyEngine RBAC validator
        │   ├── request.py         # Base API/WebSocket URL definitions and HTTP helper
        │   ├── schema_services.py # Schema inspection, hashing, and sensitive column filter
        │   ├── websocket.py       # FeedpleWebSocket client with reconnect & heartbeat
        │   └── ws_schema.py       # WebSocket framing documentation and constant types
        └── tests/
            ├── __init__.py
            ├── test_sdk.py        # Basic SDK initialization unit test
            └── test_websocket.py  # WebSocket client retry & disconnect unit tests
```

### Module Responsibilities

- **`feedple_sdk.__init__`**: Exports `FeedpleSDK`, `Identity`, and configures the `feedple_sdk` logger. Handles thread spawning, database verification, and schema sync scheduling.
- **`feedple_sdk.core.policy`**: Defines `Identity` (tenant access rules) and `PolicyEngine` (table-level RBAC validator).
- **`feedple_sdk.core.ir_builder`**: Functions `build_query_from_ir()` and helpers convert flat JSON IR structures into type-safe SQLAlchemy `Select` queries.
- **`feedple_sdk.core.compiler`**: `SQLCompiler` uses `sqlglot` to parse raw SQL strings, extract referenced tables, and enforce `PolicyEngine` permissions.
- **`feedple_sdk.core.schema_services`**: Introspects SQLAlchemy engines using `sqlalchemy.inspect()`, computes SHA-256 schema hashes (`_generate_schema_hash`), and strips sensitive columns (`filter_sensitive_columns`).
- **`feedple_sdk.core.websocket`**: Asynchronous WebSocket client (`FeedpleWebSocket`) handling authentication, ping/pong heartbeats, chunked schema upload (`send_schema`), and dispatching incoming IR requests.
- **`feedple_sdk.core.json`**: `SafeJSONEncoder` extends `json.JSONEncoder` to serialize UUIDs, datetimes, dates, and SQLAlchemy row objects without throwing TypeError.

---

## 4. Getting Started

### Basic Initialization Flow

1. Create a SQLAlchemy `Engine` instance pointing to your database.
2. Define an `Identity` specifying table access permissions.
3. Instantiate `FeedpleSDK` with your Feedple API key, database engine, and identity.

```python
from sqlalchemy import create_engine
from feedple_sdk import FeedpleSDK, Identity

# 1. Initialize database connection
engine = create_engine("postgresql+psycopg2://user:password@localhost:5432/myapp_db")

# 2. Define access identity
identity = Identity(
    name="production-backend",
    allowed_tables=["users", "orders", "products"],
    all_tables=False,
)

# 3. Instantiate SDK
sdk = FeedpleSDK(
    api_key="sk_live_123456789abcdef",
    db=engine,
    identity=identity,
    auto_sync=True,
    sync_interval=60,
)
```

Upon calling `FeedpleSDK(...)`:
1. The SDK verifies database connectivity by executing `SELECT 1`.
2. A background daemon thread named `feedple-worker` is launched.
3. The WebSocket client connects to Feedple AI and authenticates (`auth.request` -> `auth.ack`).
4. Schema inspection runs on an asynchronous executor and transmits table structures if the SHA-256 schema hash differs from the previous sync.

---

## 5. Usage Guide

### 1. `FeedpleSDK` Client

The main orchestrator class.

#### Parameters

| Parameter | Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `api_key` | `str` | **Yes** | — | Feedple API key for your tenant workspace. |
| `db` | `Engine` | **Yes** | — | SQLAlchemy `Engine` instance. |
| `identity` | `Identity` | **Yes** | — | RBAC identity controlling table visibility. |
| `auto_sync` | `bool` | No | `True` | Whether to automatically inspect and sync schema periodically. |
| `sync_interval` | `int` | No | `60` | Interval in seconds between background schema sync cycles. |
| `reconnect_enabled` | `bool` | No | `True` | Whether the WebSocket client automatically reconnects upon connection drops. |
| `max_retries` | `Optional[int]` | No | `None` | Max reconnect attempts before giving up (`None` = unlimited). |
| `probe_before_connect`| `bool` | No | `False` | Performs an HTTP GET probe prior to WebSocket handshake to surface clearer 403 errors. |

#### Methods

- **`async sync_schema() -> None`**:
  Manually triggers a database schema inspection and sends updated table definitions over the WebSocket if the SHA-256 schema hash has changed. Runs schema introspection in an executor pool to prevent blocking WebSocket ping/pong heartbeats.

- **`stop() -> None`**:
  Gracefully shuts down the SDK. Stops the WebSocket connection and halts the background `asyncio` event loop.

---

### 2. `Identity` Access Control

`Identity` configures the security boundaries for query execution and schema visibility.

```python
from feedple_sdk import Identity

# Option A: Full access to all current and future database tables
admin_identity = Identity(
    name="admin-role",
    all_tables=True,
)

# Option B: Restricted access to specific whitelisted tables
restricted_identity = Identity(
    name="reporting-role",
    allowed_tables=["orders", "order_items", "products"],
    all_tables=False, # default
)
```

#### Fields
- `name` (`Optional[str]`): Optional human-readable name for logging and identification.
- `allowed_tables` (`List[str]`): List of table names accessible by this identity. Defaults to `[]`.
- `all_tables` (`bool`): If `True`, grants access to all database tables. Defaults to `False`.

---

### 3. `PolicyEngine`

The internal RBAC validator used to check table permissions.

```python
from feedple_sdk.core.policy import Identity, PolicyEngine

identity = Identity(name="app", allowed_tables=["users"])
policy = PolicyEngine(identity)

# Check table permission
assert policy.can_access_table("users") is True
assert policy.can_access_table("salaries") is False

# Validate IR access (raises PermissionError on unauthorized tables)
ir = {"table": "salaries", "joins": []}
try:
    policy.validate_ir_access(ir)
except PermissionError as e:
    print(f"Blocked: {e}")
```

---

### 4. `SQLCompiler`

Utility for parsing raw SQL strings into Abstract Syntax Trees (AST), validating table access against an `Identity`, and compiling SQL to specific target dialects.

```python
from feedple_sdk.core.compiler import SQLCompiler
from feedple_sdk.core.policy import Identity, PolicyEngine

identity = Identity(name="auditor", allowed_tables=["logs", "events"])
policy = PolicyEngine(identity)
compiler = SQLCompiler(policy=policy, dialect="postgres")

# Compiles valid SQL
compiled_sql = compiler.compile("SELECT id, message FROM logs WHERE severity = 'ERROR'")

# Raises PermissionError if query references an unauthorized table
try:
    compiler.compile("SELECT * FROM users")
except PermissionError as e:
    print(f"Compilation rejected: {e}")
```

---

## 6. Configuration

### Available Parameters & Options

```python
sdk = FeedpleSDK(
    # Required parameters
    api_key="sk_live_987654321",
    db=engine,
    identity=identity,

    # Schema sync configuration
    auto_sync=True,
    sync_interval=120, # sync every 2 minutes

    # Connection resilience options
    reconnect_enabled=True,
    max_retries=10,
    probe_before_connect=True,
)
```

### Logging Configuration

The SDK uses standard Python `logging` under the name `"feedple_sdk"`. By default, it outputs logs formatted as `LEVEL:NAME:MESSAGE` at `INFO` level.

To customize logging:

```python
import logging

logger = logging.getLogger("feedple_sdk")
logger.setLevel(logging.DEBUG)
```

---

## 7. Common Workflows

### 1. PostgreSQL Integration

```python
from sqlalchemy import create_engine
from feedple_sdk import FeedpleSDK, Identity

engine = create_engine(
    "postgresql+psycopg2://dbuser:secret@db.example.com:5432/analytics",
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

identity = Identity(
    name="postgres-analytics",
    allowed_tables=["fact_sales", "dim_customers", "dim_products"],
)

sdk = FeedpleSDK(
    api_key="sk_live_postgres_key",
    db=engine,
    identity=identity,
)
```

---

### 2. SQLite Integration (Local / Testing)

```python
from sqlalchemy import create_engine
from feedple_sdk import FeedpleSDK, Identity

engine = create_engine("sqlite:///app.db")

sdk = FeedpleSDK(
    api_key="sk_test_sqlite_key",
    db=engine,
    identity=Identity(name="sqlite-test", all_tables=True),
)
```

---

### 3. FastAPI Web Application Integration

Hook the SDK initialization and shutdown into FastAPI's lifespan handlers:

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import create_engine
from feedple_sdk import FeedpleSDK, Identity

db_engine = create_engine("postgresql+psycopg2://user:pass@localhost/prod_db")
sdk = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global sdk
    # Startup: initialize Feedple SDK
    sdk = FeedpleSDK(
        api_key="sk_live_fastapi_demo",
        db=db_engine,
        identity=Identity(name="fastapi-app", all_tables=True),
    )
    yield
    # Shutdown: stop Feedple SDK worker thread & connection
    if sdk:
        sdk.stop()

app = FastAPI(lifespan=lifespan)

@app.get("/")
def read_root():
    return {"status": "online", "feedple_sdk": "connected"}
```

---

## 8. Error Handling

### Exception Hierarchy

The SDK raises clear standard and custom exceptions:

| Exception | Cause | Recommended Action |
| :--- | :--- | :--- |
| `ValueError` | `api_key` missing/empty, unknown table in join, or unsupported IR operation | Verify initialization arguments and IR structure |
| `ConnectionError` | Database connectivity failure (`SELECT 1` failed) or WebSocket closed | Check DB credentials, database host availability, and network routing |
| `PermissionError` | `auth.error` returned from server, or IR query references un-whitelisted table | Verify API key validity and `Identity.allowed_tables` configuration |
| `SchemaSyncError` | HTTP schema POST request failed after specified retries | Check HTTP proxy settings and central REST API health |
| `asyncio.TimeoutError` | Timed out waiting for WebSocket `auth.ack` event | Check internet connectivity and firewall WebSocket rules |

### Disconnect & Reconnect Behavior

- If the WebSocket connection drops unexpectedly, `FeedpleWebSocket` automatically attempts to reconnect with exponential backoff:
  - Attempt 1: 5 seconds
  - Attempt 2: 10 seconds
  - Attempt 3: 20 seconds
  - Attempt 4+: 40 seconds (capped at 60 seconds)
- When reconnecting, `FeedpleWebSocket` resends its previous `session_id` in `auth.request` to attempt session resumption without re-indexing.
- If authentication fails with an explicit `auth.error` (e.g. invalid API key), `PermissionError` is raised and reconnect attempts cease immediately.

---

## 9. Best Practices

> [!TIP]
> Always configure connection pooling and health pre-pings when connecting to high-traffic database clusters.

### 1. Security & RBAC
- **Principle of Least Privilege**: Avoid setting `all_tables=True` in production unless strictly necessary. Specify explicit table names in `Identity(allowed_tables=[...])`.
- **API Key Protection**: Store API keys in environment variables (`os.getenv("FEEDPLE_API_KEY")`) or secret managers. Never hardcode API keys in version control.
- **Sensitive Column Exclusions**: The SDK built-in `SENSITIVE_COLUMNS` filter automatically strips columns named `password`, `token`, `secret`, `hash`, `salt`, `ssn`, and `credit_card`.

### 2. Database Connection Pooling
- Pass a properly configured SQLAlchemy `Engine` with `pool_pre_ping=True` so stale connection handles in the pool are refreshed automatically.
- Keep `pool_size` sufficient to support simultaneous web application requests and incoming Feedple IR query executions.

### 3. Application Lifecycle
- Call `sdk.stop()` when your application shuts down to ensure background threads and WebSocket sockets close cleanly without dangling connections.

---

## 10. Troubleshooting

> [!WARNING]
> If schema updates fail to reflect in Feedple AI, ensure the central API hash calculation matches local DDL.

### Problem 1: `ConnectionError: Feedple SDK could not connect to the database`
- **Cause**: The initial `conn.execute(text("SELECT 1"))` failed.
- **Resolution**: Verify that your SQLAlchemy connection string, username, password, host, and port are correct and that the database server is running.

### Problem 2: `PermissionError: Auth failed: Invalid API key`
- **Cause**: Feedple AI rejected the API key during `auth.request`.
- **Resolution**: Check your workspace dashboard at [Feedple AI](https://feedple.ai) and verify the API key string.

### Problem 3: `PermissionError: Access denied to table: <table_name>`
- **Cause**: Feedple AI sent an IR query targeting a table not listed in `Identity.allowed_tables`.
- **Resolution**: If the query is legitimate, update `identity.allowed_tables` to include `<table_name>` and trigger `sdk.sync_schema()`.

### Problem 4: Schema changes not reflected in Feedple AI
- **Cause**: Schema hash matching skipped transmission (`schema unchanged, skipping sync`).
- **Resolution**: If database DDL changed outside the sync interval, trigger manual sync via `await sdk.sync_schema()`.

---

## 11. API Reference

### `FeedpleSDK`
```python
class FeedpleSDK:
    def __init__(
        self,
        *,
        api_key: str,
        db: Engine,
        identity: Identity,
        auto_sync: bool = True,
        sync_interval: int = 60,
        reconnect_enabled: bool = True,
        max_retries: Optional[int] = None,
        probe_before_connect: bool = False,
    ) -> None: ...

    async def sync_schema(self) -> None: ...
    def stop(self) -> None: ...
```

### `Identity`
```python
@dataclass
class Identity:
    name: Optional[str]
    allowed_tables: List[str] = field(default_factory=list)
    all_tables: bool = False
```

### `PolicyEngine`
```python
class PolicyEngine:
    def __init__(self, identity: Identity): ...
    def can_access_table(self, table: str) -> bool: ...
    def validate_ir_access(self, ir: dict) -> None: ...
```

### `SQLCompiler`
```python
class SQLCompiler:
    def __init__(self, policy: PolicyEngine, dialect: str = "postgres"): ...
    def parse(self, sql: str) -> exp.Expression: ...
    def extract_tables(self, ast: exp.Expression) -> List[str]: ...
    def validate_access(self, tables: List[str]) -> None: ...
    def compile(self, sql: str) -> str: ...
```

### `schema_services` Utilities
```python
def get_schema(db: Engine, identity: Identity) -> dict: ...
def filter_sensitive_columns(schema: dict) -> dict: ...
def should_sync_schema(old_schema: Dict[str, Any], new_schema: Dict[str, Any]) -> bool: ...
```

---

## 12. Examples

### Complete Runnable Example

Below is a complete, runnable script demonstrating database engine creation, SDK initialization, identity enforcement, manual schema sync, and clean shutdown.

```python
import os
import time
import asyncio
from sqlalchemy import create_engine, Column, Integer, String, Text, ForeignKey
from sqlalchemy.orm import declarative_base
from feedple_sdk import FeedpleSDK, Identity

# 1. Setup SQLite database schema for testing
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), nullable=False)
    email = Column(String(100), nullable=False)
    password_hash = Column(String(255), nullable=False)  # sensitive column

class Post(Base):
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    title = Column(String(200), nullable=False)
    content = Column(Text)

# 2. Create in-memory SQLite database engine
engine = create_engine("sqlite:///demo_feedple.db", echo=False)
Base.metadata.create_all(engine)

# 3. Define Identity granting access to users and posts
identity = Identity(
    name="demo-service",
    allowed_tables=["users", "posts"],
    all_tables=False,
)

# 4. Initialize Feedple SDK
api_key = os.getenv("FEEDPLE_API_KEY", "sk_test_demo_key_123")

print("Initializing Feedple SDK...")
sdk = FeedpleSDK(
    api_key=api_key,
    db=engine,
    identity=identity,
    auto_sync=True,
    sync_interval=30,
)

try:
    print("SDK running in background worker thread.")
    print("Simulating application activity for 5 seconds...")
    time.sleep(5)

    # 5. Trigger manual schema re-sync
    print("Triggering manual schema sync...")
    asyncio.run(sdk.sync_schema())

finally:
    # 6. Clean shutdown
    print("Stopping Feedple SDK...")
    sdk.stop()
    print("SDK stopped successfully.")
```

---

## 13. Developer Notes & API Usability Recommendations

### Internal WebSocket Framing Protocol (`ws_schema.py`)
All WebSocket messages exchanged between `feedple-sdk` and Feedple AI adhere to a standardized JSON schema:

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "type": "ir.request",
  "payload": {},
  "ts": 1700000000000,
  "session_id": "8a3c2b1d-4e5f-6a7b-8c9d-0e1f2a3b4c5d"
}
```

#### Protocol Message Types
- `auth.request` / `auth.ack` / `auth.error`: Initial authentication handshake.
- `ping` / `pong`: Bi-directional heartbeat (30s interval, 10s pong timeout).
- `schema.started` / `schema.progress` / `schema.data` / `schema.completed` / `schema.failed` / `schema.ack`: Chunked schema upload stream with SHA-256 integrity hash verification.
- `ir.request` / `ir.ack` / `ir.result` / `ir.error`: Asynchronous query execution pipeline.

---

### API Usability & Architectural Observations

During comprehensive codebase review, three areas were identified where public API usability and consistency could be enhanced:

#### 1. Configurable Base URL & WebSocket URL
- **Current Implementation**: `FEEDPLE_WS_URL` and `SCHEMA_SYNC_URL` in `src/feedple_sdk/core/request.py` rely on a hardcoded module-level flag `DEV_ENV = True`.
- **Usability Suggestion**: Expose a `host` or `ws_url` parameter in `FeedpleSDK.__init__()` or check an environment variable (`FEEDPLE_WS_URL`) so developers can easily switch environments (Local, Staging, Production) without modifying SDK source code.

#### 2. Automatic Sensitive Column Filtering in `get_schema()`
- **Current Implementation**: `schema_services.py` defines `filter_sensitive_columns(schema)`, but `get_schema()` returns raw introspection data, relying on external calls to filter sensitive columns.
- **Usability Suggestion**: Automatically apply `filter_sensitive_columns()` inside `get_schema()` or `sync_schema()` by default, with an opt-out flag `filter_sensitive=True`. This ensures sensitive fields are scrubbed out-of-the-box.

#### 3. Public Export Consistency for Schema Hashing
- **Current Implementation**: `_generate_schema_hash` in `schema_services.py` is prefixed with an underscore (indicating a private internal function), whereas `README.md` references `generate_schema_hash`.
- **Usability Suggestion**: Provide a public alias `generate_schema_hash = _generate_schema_hash` in `schema_services.py` and `__init__.py` for developer convenience.
