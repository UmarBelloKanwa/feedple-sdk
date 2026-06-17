import json
from typing import Dict, Any, Optional
import urllib.request
import urllib.error

DEV_ENV = True

FEEDPLE_API_BASE_URL = ("localhost:8000" if DEV_ENV else "https://feedple-ai.onrender.com") + "/api/py/v1"

SCHEMA_SYNC_URL = f"{FEEDPLE_API_BASE_URL}/schema/sync"
QUERY_WEBSOCKET_URL = f"{FEEDPLE_API_BASE_URL}/query"

class SchemaSyncError(Exception):
    pass

def _post_json_schema(
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 10,
) -> Dict[str, Any]:
    """
    Minimal HTTP POST using stdlib only. No external dependencies.
    """
    data = json.dumps(payload).encode("utf-8")

    request_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    if headers:
        request_headers.update(headers)

    req = urllib.request.Request(
        url=SCHEMA_SYNC_URL,
        data=data,
        headers=request_headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        raise SchemaSyncError(f"HTTP {e.code}: {body}")
    except Exception as e:
        raise SchemaSyncError(f"Network error: {str(e)}")

