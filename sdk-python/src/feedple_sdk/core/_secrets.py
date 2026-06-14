from fastapi import HTTPException

# inside the library, not exposed to the tenant
_INTERNAL_SECRET = "your-private-secret-never-shipped-in-docs"

def verify_secret_key(x_secret_key: str) -> None:
    if x_secret_key != _INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")

