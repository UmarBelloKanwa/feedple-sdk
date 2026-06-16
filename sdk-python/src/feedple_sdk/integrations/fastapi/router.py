# router.py
from fastapi import APIRouter, Query, Header, Request, HTTPException
from sqlalchemy import text, inspect
from feedple_sdk.core._secrets import verify_secret_key
from feedple_sdk.core.routes import Tags, PREFIX, QUERY, SCHEMA, HEALTH
from feedple_sdk.integrations.fastapi.schema import get_schema

router = APIRouter(prefix=PREFIX, tags=Tags)

@router.get(HEALTH)
def health():
    return {"status": "ok"}

@router.get(SCHEMA)
def schema(
    request: Request,
    x_secret_key: str = Header(..., alias="X-Secret-Key"),
):
    verify_secret_key(x_secret_key)
    sdk = request.app.state.feedple
    return get_schema(sdk.db, sdk.identity)

@router.post(QUERY)
def query(
    request: Request,
    sql: str = Query(...),
    x_secret_key: str = Query(..., alias="X-Secret-Key")
):
    verify_secret_key(x_secret_key)
    sdk = request.app.state.feedple

    try:
        compiler = sdk._build_compiler()
        compiled_sql = compiler.compile(sql)

    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    with sdk.db.connect() as conn:
        result = conn.execute(text(compiled_sql))
        rows = [dict(r._mapping) for r in result]

    return {
        "rows": rows,
        "count": len(rows),
    }
