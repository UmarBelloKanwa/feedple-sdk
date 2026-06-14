# For FastAPI router only
from sqlalchemy import inspect, Engine

def get_schema(db: Engine, allowed_tables: list) -> dict:
    inspector = inspect(db)
    result = {}

    for table in allowed_tables:
        pk = inspector.get_pk_constraint(table)
        fks = inspector.get_foreign_keys(table)
        indexes = inspector.get_indexes(table)
        unique = inspector.get_unique_constraints(table)

        result[table] = {
            "columns": [
                {
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col["nullable"],
                    "default": str(col["default"]) if col["default"] is not None else None,
                }
                for col in inspector.get_columns(table)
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

    return result