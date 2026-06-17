from sqlalchemy import create_engine
from feedple_sdk import Identity, FeedpleSDK

db = create_engine("sqlite:///:memory:")

sdk = FeedpleSDK(
    db=db,
    api_key="your_api_key_here",
    identity=Identity(
        name="admin",
        all_tables=True,
    )
)