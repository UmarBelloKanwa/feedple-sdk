import json
import hashlib
import time
from typing import Dict, Any, Optional
from sqlalchemy import inspect, Engine
from .request import _post_json_schema, SchemaSyncError
from feedple_sdk.core.policy import Identity
from sqlalchemy.exc import NoSuchTableError

def _normalize_schema(schema: Dict[str, Any]) -> str:
    """
    Normalize schema into a deterministic JSON string for hashing.
    sort_keys ensures consistent ordering across environments.
    """
    return json.dumps(schema, sort_keys=True, separators=(",", ":"))


def _generate_schema_hash(schema: Dict[str, Any]) -> str:
    """
    SHA-256 hash of the normalized schema for change detection.
    """
    return hashlib.sha256(_normalize_schema(schema).encode("utf-8")).hexdigest()


def send_schema_to_api(
    *,
    schema: Dict[str, Any],
    previous_hash: Optional[str] = None,
    api_key: Optional[str] = None,
    version: Optional[int] = None,
    retry: int = 3,
    backoff_seconds: float = 0.5,
) -> Dict[str, Any]:
    """
    Sends database schema to your central API.

    - Skips sync if schema has not changed in the central API
    - Attaches Authorization header if api_key is provided
    - Retries with exponential backoff on failure
    """
    schema_hash = _generate_schema_hash(schema)

    if previous_hash and previous_hash == schema_hash:
        return {
            "status": "skipped",
            "reason": "no_change",
            "schema_hash": schema_hash,
        }

    payload = {
        "schema": schema,
        "schema_version": version,
        "timestamp": int(time.time()),
    }
    
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_error = None

    for attempt in range(retry):
        try:
            response = _post_json_schema(payload, headers=headers)
            return {
                "status": "success",
                "schema_hash": schema_hash,
                "response": response,
            }
        except SchemaSyncError as e:
            last_error = str(e)
            if attempt < retry - 1:
                time.sleep(backoff_seconds * (2 ** attempt))

    raise SchemaSyncError(f"Failed after {retry} attempts: {last_error}")


def should_sync_schema(old_schema: Dict[str, Any], new_schema: Dict[str, Any]) -> bool:
    """
    Lightweight pre-check before making an API call.
    Returns True if schemas differ and a sync is needed.
    """
    return _generate_schema_hash(old_schema) != _generate_schema_hash(new_schema)

def get_schema(db: Engine, identity: Identity) -> dict:
    with db.connect() as conn:
        inspector = inspect(conn)
        tables = inspector.get_table_names() if identity.all_tables else identity.allowed_tables
        result = {}

        for table in tables:
            try:
                pk = inspector.get_pk_constraint(table)
                fks = inspector.get_foreign_keys(table)
                indexes = inspector.get_indexes(table)
                unique = inspector.get_unique_constraints(table)
                columns = inspector.get_columns(table)

                result[table] = {
                    "columns": [
                        {
                            "name": col["name"],
                            "type": str(col["type"]),
                            "nullable": col["nullable"],
                            "default": str(col["default"]) if col["default"] is not None else None,
                        }
                        for col in columns
                    ],
                    "primary_key": pk.get("constrained_columns", []),
                    "foreign_keys": [
                        {
                            "columns": fk["constrained_columns"],
                            "references_table": fk["referred_table"],
                            "references_columns": fk["referred_columns"],
                        }
                        for fk in fks
                    ],
                    "indexes": [
                        {
                            "name": idx["name"],
                            "columns": idx["column_names"],
                            "unique": idx["unique"],
                        }
                        for idx in indexes
                    ],
                    "unique_constraints": [
                        {
                            "name": uc["name"],
                            "columns": uc["column_names"],
                        }
                        for uc in unique
                    ],
                }
            except NoSuchTableError:
                raise ValueError(f"Table '{table}' does not exist in the database")

    return result

SENSITIVE_COLUMNS = {"password", "token", "secret", "hash", "salt", "ssn", "credit_card"}

def filter_sensitive_columns(schema: dict) -> dict:
    for table in schema.values():
        table["columns"] = [
            col for col in table["columns"]
            if col["name"].lower() not in SENSITIVE_COLUMNS
        ]
    return schema

# def on_migration_complete():
#     schema = introspect_db() #db
#     sdk.sync(schema)