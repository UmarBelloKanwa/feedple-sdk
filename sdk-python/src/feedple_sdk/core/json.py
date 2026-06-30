import json
from uuid import UUID
from datetime import datetime, date

class SafeJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        # 1. Handle UUIDs safely
        if isinstance(obj, UUID):
            return str(obj)
            
        # 2. Handle datetimes cleanly (strips internal timezone circular dependencies)
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
            
        # 3. Handle SQLAlchemy Row/Mapping objects if passed directly
        if hasattr(obj, "_asdict"):
            return obj._asdict()
        if hasattr(obj, "__dict__"):
            # Fallback to prevent serialization crashes on complex custom objects
            return {k: v for k, v in obj.__dict__.items() if not k.startswith('_')}
            
        return super().default(obj)