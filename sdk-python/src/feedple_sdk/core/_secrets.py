from fastapi import HTTPException

#cryptographically random string: inside the library, not exposed to the tenant
_INTERNAL_SECRET = "ec2e127c815d00af8a7e3b4de3520c409b16f4150d2730b5db730c7422182647"

def verify_secret_key(x_secret_key: str) -> None:
    if x_secret_key != _INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")

