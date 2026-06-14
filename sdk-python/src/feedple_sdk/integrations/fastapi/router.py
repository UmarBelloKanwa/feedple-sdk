# router.py
from fastapi import APIRouter, Query, Request, HTTPException
from sqlalchemy import text
from feedple_sdk.core._secrets import verify_secret_key


router = APIRouter(prefix="/feedple", tags=["feedple"])


@router.get("/query")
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