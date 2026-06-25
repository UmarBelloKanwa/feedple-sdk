# Every message in both directions uses this structure:
{
    "id": "uuid4",          # correlation ID, links requests to responses
    "type": "string",       # message type (see below)
    "payload": {},          # type-specific data
    "ts": 1234567890,       # unix timestamp ms
    "session_id": "uuid4"   # for resume after reconnect
}

# ── Auth ────────────────────────────────────────────────
AUTH_REQUEST    = "auth.request"     # SDK → API, on connect
AUTH_ACK        = "auth.ack"         # API → SDK, success
AUTH_ERROR      = "auth.error"       # API → SDK, failure, close connection

# ── Heartbeat ───────────────────────────────────────────
PING            = "ping"             # either direction
PONG            = "pong"             # reply to ping

# ── Schema Sync ─────────────────────────────────────────
SCHEMA_STARTED      = "schema.started"      # SDK → API
SCHEMA_PROGRESS     = "schema.progress"     # SDK → API
SCHEMA_DATA         = "schema.data"         # SDK → API, chunked
SCHEMA_COMPLETED    = "schema.completed"    # SDK → API
SCHEMA_FAILED       = "schema.failed"       # SDK → API
SCHEMA_ACK          = "schema.ack"          # API → SDK, confirm receipt

# ── IR Execution ────────────────────────────────────────
IR_REQUEST      = "ir.request"       # API → SDK
IR_ACK          = "ir.ack"           # SDK → API, confirm receipt
IR_RESULT       = "ir.result"        # SDK → API, execution result
IR_ERROR        = "ir.error"         # SDK → API, execution failed

# ── Errors ──────────────────────────────────────────────
ERROR           = "error"            # generic error either direction

# Auth Flow
# SDK connects and immediately sends auth before anything else. 
# API closes the connection if auth doesn't arrive within 5 seconds.

null = None
# SDK → API  (first message, always)
{
    "id": "a1b2c3",
    "type": "auth.request",
    "payload": {
        "api_key": "sk_live_...",
        "session_id": "uuid4",      # new session or resume ID
        "sdk_version": "0.1.0",
    },
    "ts": 1700000000000,
    "session_id": null
}

# API → SDK  (success)
{
    "id": "d4e5f6",
    "type": "auth.ack",
    "payload": {
        "tenant_id": "uuid4",
        "session_id": "uuid4",      # confirmed session ID
    },
    "ts": 1700000000010,
    "session_id": "uuid4"
}

# API → SDK  (failure, connection closes after this)
{
    "id": "g7h8i9",
    "type": "auth.error",
    "payload": {
        "reason": "Invalid API key"
    },
    "ts": 1700000000010,
    "session_id": null
}

# Schema Sync Flow

# 1. SDK → API: notify extraction started
{
    "id": "s001",
    "type": "schema.started",
    "payload": {
        "table_count": 12,          # total tables to process
    },
    "ts": 1700000001000,
    "session_id": "uuid4"
}

# 2. SDK → API: progress per table (sent for each table)
{
    "id": "s002",
    "type": "schema.progress",
    "payload": {
        "table": "orders",
        "processed": 3,
        "total": 12,
        "percent": 25,
    },
    "ts": 1700000001500,
    "session_id": "uuid4"
}

# 3. SDK → API: schema data (chunked for large schemas)
{
    "id": "s003",
    "type": "schema.data",
    "payload": {
        "chunk_index": 0,
        "chunk_total": 2,
        "data": { "orders": { ... }, "users": { ... } },
        "schema_hash": "sha256...",  # hash of full schema, sent with every chunk
    },
    "ts": 1700000002000,
    "session_id": "uuid4"
}

# 4. SDK → API: all chunks sent
{
    "id": "s005",
    "type": "schema.completed",
    "payload": {
        "schema_hash": "sha256...",
        "table_count": 12,
        "duration_ms": 1200,
    },
    "ts": 1700000002500,
    "session_id": "uuid4"
}

# 5. API → SDK: confirm full schema received and stored
{
    "id": "s006",
    "type": "schema.ack",
    "payload": {
        "schema_hash": "sha256...",
        "status": "stored",         # or "skipped" if no change
        "schema_version": 4,
    },
    "ts": 1700000002600,
    "session_id": "uuid4"
}

# on failure at any point
{
    "id": "s007",
    "type": "schema.failed",
    "payload": {
        "reason": "Database connection lost during extraction",
        "at_table": "invoices",
        "processed": 7,
        "total": 12,
    },
    "ts": 1700000002000,
    "session_id": "uuid4"
}


# IR Execution Flow
# 1. API → SDK: send IR to execute
{
    "id": "ir001",
    "type": "ir.request",
    "payload": {
        "ir": {
            "operation": "select",
            "table": "orders",
            "filters": [{ "column": "status", "op": "eq", "value": "pending" }],
            "limit": 100,
        }
    },
    "ts": 1700000005000,
    "session_id": "uuid4"
}

# 2. SDK → API: confirm received, execution starting
{
    "id": "ir002",
    "type": "ir.ack",
    "payload": {
        "request_id": "ir001",      # links back to the request
    },
    "ts": 1700000005010,
    "session_id": "uuid4"
}

# 3. SDK → API: result
{
    "id": "ir003",
    "type": "ir.result",
    "payload": {
        "request_id": "ir001",
        "rows": [ { "id": 1, "status": "pending" } ],
        "count": 1,
        "duration_ms": 42,
    },
    "ts": 1700000005100,
    "session_id": "uuid4"
}

# on failure
{
    "id": "ir004",
    "type": "ir.error",
    "payload": {
        "request_id": "ir001",
        "reason": "Access denied to table: invoices",
        "code": "RBAC_DENIED",
    },
    "ts": 1700000005050,
    "session_id": "uuid4"
}

# Heartbeat
# Both sides send ping every 30 seconds. If no pong arrives within 10 seconds, treat connection as dead and reconnect.

# either direction
{ "id": "p001", "type": "ping", "payload": {}, "ts": 1700000010000, "session_id": "uuid4" }
{ "id": "p002", "type": "pong", "payload": {}, "ts": 1700000010005, "session_id": "uuid4" }

# Reconnect and Resume
# SDK stores session_id from auth.ack
# On reconnect, sends same session_id in auth.request
{
    "id": "a001",
    "type": "auth.request",
    "payload": {
        "api_key": "sk_live_...",
        "session_id": "previous-session-uuid",  # resume attempt
        "sdk_version": "0.1.0",
    },
    #...
}

# API resumes if session is still valid (within TTL)
# API issues new session_id if previous expired