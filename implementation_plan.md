# PHP SDK — Feature-Parity Implementation Plan

## Overview

The Python SDK is a **WebSocket-based database schema sync and IR query execution SDK** for the Feedple AI platform. It:

1. Connects to Feedple's WebSocket endpoint, authenticates with an API key, and maintains a persistent connection.
2. Periodically inspects the tenant's database schema and syncs it to the Feedple backend (via chunked WebSocket messages).
3. Listens for incoming IR (Intermediate Representation) query requests from the server, executes them against the tenant's database (with RBAC enforcement), and returns results.
4. Runs everything on a background thread with an async event loop, keeping the main application non-blocking.

PHP has no native async event loop or coroutines — the adaptation strategy is:
- Use **ReactPHP** (event loop + WebSocket client) as the PHP equivalent of Python's `asyncio` + `websockets`.
- Use **PDO** as the DB abstraction layer (equivalent to SQLAlchemy Engine).
- Use **PSR-3 Logger** interface for logging.
- Implement the IR query builder in pure PHP (no SQLAlchemy — we use parameterized PDO statements built from the IR).
- Implement schema introspection via PDO / INFORMATION_SCHEMA queries.
- Run the WebSocket event loop in a **separate process** (via `pcntl_fork`) or blocking foreground mode — the PHP SDK will offer both.

---

## Proposed File Structure

```
sdk-php/
├── composer.json                    (updated with deps)
├── src/
│   ├── FeedpleSDK.php               (main SDK class — PSR equivalent of __init__.py)
│   ├── index.php                    (empty placeholder, kept)
│   └── Core/
│       ├── FeedpleWebSocket.php     (WebSocket client + reconnect logic)
│       ├── SchemaServices.php       (schema introspection + hash + sync)
│       ├── PolicyEngine.php         (Identity + RBAC)
│       ├── IrBuilder.php            (IR → parameterized SQL)
│       ├── SqlCompiler.php          (raw SQL validator/re-compiler)
│       ├── JsonSerializer.php       (safe JSON encoding)
│       └── Exceptions/
│           ├── SchemaSyncException.php
│           ├── IrExecutionException.php
│           └── AuthException.php
├── tests/
│   ├── FeedpleSdkTest.php
│   ├── IrBuilderTest.php
│   ├── SchemaServicesTest.php
│   └── PolicyEngineTest.php
```

---

## Proposed Changes

### `composer.json` — [MODIFY]
Add required dependencies:
- `react/event-loop` — event loop (like asyncio)  
- `ratchet/pawl` — ReactPHP WebSocket client (like `websockets` library)
- `psr/log` — PSR-3 logger interface
- `phpunit/phpunit` — testing (like pytest)

---

### Core Components

#### [NEW] `src/FeedpleSDK.php`
Main SDK class. Mirrors Python's `FeedpleSDK.__init__`:
- Constructor accepts `api_key`, `PDO $db`, `Identity $identity`, `auto_sync`, `sync_interval`, `reconnect_enabled`, `max_retries`, `probe_before_connect`
- Validates `api_key` — throws `InvalidArgumentException` if empty
- Verifies DB connection (`SELECT 1`) — throws `RuntimeException` on failure
- Creates `FeedpleWebSocket`, applies connection options, registers IR handler
- Starts the ReactPHP event loop (blocking, intended to run via background process/CLI)
- Exposes `stop()` method
- `syncSchema()` — inspects schema, hashes it, sends only if changed
- `_executeIr(array $ir): array` — validates IR access, builds query, executes, returns rows/count/duration

#### [NEW] `src/Core/FeedpleWebSocket.php`
WebSocket client. Mirrors Python's `FeedpleWebSocket`:
- Manages connection to `FEEDPLE_WS_URL` (configurable between dev/prod)
- Sends `auth.request` on connect, handles `auth.ack` / `auth.error`
- Heartbeat: sends `ping` every 30s
- Listens for `ir.request` → dispatches to registered handler → sends `ir.ack`, `ir.result` or `ir.error`
- `sendSchema(array $schema, int $chunkSize = 10)` — chunked schema sync messages
- Reconnect with exponential backoff, max retries, optional HTTP probe
- `waitUntilAuthenticated(float $timeout)` — blocks until auth event fires
- `stop()` — sets stop flag

#### [NEW] `src/Core/SchemaServices.php`
Database schema introspection. Mirrors Python's `schema_services.py`:
- `getSchema(PDO $db, Identity $identity): array` — reflects tables/columns/PKs/FKs/indexes/unique constraints using `INFORMATION_SCHEMA` or dialect-specific queries
- `generateSchemaHash(array $schema): string` — deterministic SHA-256 of sorted JSON
- `normalizeSchema(array $schema): string`
- `shouldSyncSchema(array $old, array $new): bool`
- `filterSensitiveColumns(array $schema): array` — strips password/token/secret/etc columns
- `SENSITIVE_COLUMNS` constant

#### [NEW] `src/Core/PolicyEngine.php`
RBAC. Mirrors Python's `Identity` dataclass + `PolicyEngine`:
- `Identity` class with `name`, `allowedTables[]`, `allTables` (bool)
- `PolicyEngine` class:
  - `canAccessTable(string $table): bool`
  - `validateIrAccess(array $ir): void` — throws `PermissionException` if denied

#### [NEW] `src/Core/IrBuilder.php`
IR → SQL query builder. Mirrors Python's `ir_builder.py`:
- `buildQueryFromIr(array $ir): array` returns `['sql' => string, 'params' => array]`
- Supports: `fields`, `joins` (INNER/LEFT), `filters` (eq/neq/gt/gte/lt/lte/in/like/ilike), `group_by`, `having`, `order_by`, `limit`, `offset`
- Uses parameterized query building (no string interpolation) — safe against SQL injection
- Allowed aggregation functions: count, sum, avg, min, max

#### [NEW] `src/Core/SqlCompiler.php`
Raw SQL validator. Mirrors Python's `SQLCompiler`:
- `parse(string $sql): array` — parses SQL into a simple AST (table names extraction via regex/parsing)
- `extractTables(string $sql): array` — extracts table names referenced in the SQL
- `validateAccess(array $tables): void`
- `compile(string $sql): string` — validates access, returns the SQL (PHP has no sqlglot equivalent — we parse table names from raw SQL with a regex-based extractor)

#### [NEW] `src/Core/JsonSerializer.php`
Safe JSON encoding. Mirrors Python's `SafeJSONEncoder`:
- `encode(mixed $data): string` — handles DateTime, nested objects, removes private properties
- Static helper `safeEncode(mixed $value): mixed` — recursively serializes complex types

#### [NEW] `src/Core/Exceptions/` — Three exception classes:
- `SchemaSyncException extends RuntimeException`
- `IrExecutionException extends RuntimeException`
- `AuthException extends RuntimeException`

---

### Constants / Config

URL constants (mirrors `request.py`):
```php
const DEV_ENV = true;
const FEEDPLE_API_BASE_URL = 'localhost:8000/api/v1'; // or prod
const FEEDPLE_WS_URL = 'ws://localhost:8000/api/v1/tenants/ws'; // or wss://
```

WebSocket timing constants (mirrors `websocket.py`):
```php
const PING_INTERVAL = 30;
const PONG_TIMEOUT = 10;
const RECONNECT_DELAY = 5;
const MAX_RECONNECT_DELAY = 60;
```

---

### Tests

#### [MODIFY] `tests/FeedpleSdkTest.php`
- Test that missing `api_key` throws `InvalidArgumentException`
- Test DB connection failure throws `RuntimeException`

#### [NEW] `tests/IrBuilderTest.php`
- Test basic SELECT IR → SQL with params
- Test unsupported operation throws `InvalidArgumentException`
- Test all filter operators
- Test JOIN, GROUP BY, ORDER BY, LIMIT/OFFSET

#### [NEW] `tests/SchemaServicesTest.php`
- Test `generateSchemaHash` produces consistent SHA-256
- Test `shouldSyncSchema` detects changes
- Test `filterSensitiveColumns` strips sensitive columns

#### [NEW] `tests/PolicyEngineTest.php`
- Test `all_tables=true` allows any table
- Test `allowedTables` list enforcement
- Test `validateIrAccess` denies unlisted tables in JOIN

---

## Verification Plan

### Automated Tests
```bash
cd sdk-php && composer install
./vendor/bin/phpunit tests/
```

### Manual Verification
- Instantiate `FeedpleSDK` with a SQLite in-memory DB — verify it doesn't throw on construction.
- Run `stop()` immediately — verify clean shutdown.
