from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Identity:
    name: Optional[str]
    allowed_tables: List[str]

class PolicyEngine:
    def __init__(self, identity: Identity):
        self.identity = identity

    # ---------------- RBAC ----------------
    def can_access_table(self, table: str) -> bool:
        return table in self.identity.allowed_tables