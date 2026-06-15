from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Identity:
    name: Optional[str]
    allowed_tables: List[str] = field(default_factory=list)
    all_tables: bool = False

class PolicyEngine:
    def __init__(self, identity: Identity):
        self.identity = identity

    # ---------------- RBAC ----------------
    def can_access_table(self, table: str) -> bool:
        if self.identity.all_tables:
            return True
        return table in self.identity.allowed_tables