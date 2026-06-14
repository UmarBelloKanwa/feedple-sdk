from fastapi import FastAPI
from sqlalchemy import create_engine
from feedple_sdk.fastapi import Feedple, Identity, Role

app = FastAPI()
db = create_engine("postgresql://...")

sdk = Feedple(
    app=app,
    db=db,
    identity=Identity(
        name="admin",
        allowed_tables=["users", "orders"],
    )
)