from fastapi import FastAPI
from sqlalchemy import create_engine
from feedple_sdk import Identity
from feedple_sdk.integrations.fastapi import Feedple 

app = FastAPI()
db = create_engine("sqlite:///:mem1ory:")

sdk = Feedple(
    app=app,
    db=db,
    identity=Identity(
        name="admin",
        allowed_tables=["users", "orders"],
    )
)