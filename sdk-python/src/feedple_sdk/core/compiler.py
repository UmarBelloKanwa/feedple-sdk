import sqlglot
from sqlglot import exp
from typing import List
from .policy import PolicyEngine


class SQLCompiler:
    def __init__(self, policy: PolicyEngine, dialect: str = "postgres"):
        self.policy = policy
        self.dialect = dialect

    def parse(self, sql: str) -> exp.Expression:
        return sqlglot.parse_one(sql, read=self.dialect)

    def extract_tables(self, ast: exp.Expression) -> List[str]:
        return [t.name for t in ast.find_all(exp.Table) if t.name]

    def validate_access(self, tables: List[str]) -> None:
        if self.policy.identity.all_tables:
            return
        
        for table in tables:
            if not self.policy.can_access_table(table):
                raise PermissionError(f"Access denied to table: {table}")

    def compile(self, sql: str) -> str:
        ast = self.parse(sql)
        tables = self.extract_tables(ast)
        self.validate_access(tables)
        return ast.sql(dialect=self.dialect)