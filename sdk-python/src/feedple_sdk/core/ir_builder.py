# feedple_sdk/core/ir_builder.py
from sqlalchemy import select, table, column, and_, func
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Select

_ALLOWED_FUNCTIONS = {"count", "sum", "avg", "min", "max"}

_OPERATOR_BUILDERS = {
    "eq": lambda col, val: col == val,
    "neq": lambda col, val: col != val,
    "gt": lambda col, val: col > val,
    "gte": lambda col, val: col >= val,
    "lt": lambda col, val: col < val,
    "lte": lambda col, val: col <= val,
}


def build_query_from_ir(ir: dict) -> Select:
    """
    Translates the structured IR your server sends into a SQLAlchemy
    Core Select construct. Filter/comparison values become bound
    parameters here (via normal Python operator overloads on Column,
    e.g. col == value), not embedded text — they're never part of a
    SQL string at any point, so there's no escaping step to trust.
    The resulting Select can be passed directly to conn.execute(stmt),
    or compiled to a string + params if you need the text for logging
    or for re-validating through compiler.compile().
    """
    if ir.get("operation") != "query":
        raise NotImplementedError(f"Unsupported IR operation: {ir.get('operation')}")

    tables_by_name = {ir["table"]: table(ir["table"])}
    for j in ir.get("joins") or []:
        tables_by_name[j["table"]] = table(j["table"])

    select_cols = _build_select_columns(ir.get("fields") or [], tables_by_name)
    stmt = select(*select_cols).select_from(tables_by_name[ir["table"]])

    for j in ir.get("joins") or []:
        join_tbl = tables_by_name[j["table"]]
        on_clause = _build_join_condition(j["on"], tables_by_name)
        stmt = stmt.join(join_tbl, on_clause, isouter=(j.get("type", "inner").lower() == "left"))

    filters = ir.get("filters") or []
    if filters:
        stmt = stmt.where(and_(*[_build_filter_condition(f, tables_by_name) for f in filters]))

    if ir.get("group_by"):
        group_by = ir["group_by"] if isinstance(ir["group_by"], list) else [ir["group_by"]]
        stmt = stmt.group_by(*[_resolve_column(g, tables_by_name) for g in group_by])

    if ir.get("order_by"):
        order_by = ir["order_by"] if isinstance(ir["order_by"], list) else [ir["order_by"]]
        stmt = stmt.order_by(*[_resolve_column(o, tables_by_name) for o in order_by])

    if ir.get("limit") is not None:
        stmt = stmt.limit(int(ir["limit"]))

    if ir.get("offset") is not None:
        stmt = stmt.offset(int(ir["offset"]))

    return stmt


def _build_select_columns(fields: list[dict], tables_by_name: dict) -> list[ColumnElement]:
    if not fields:
        # SELECT * across all referenced tables
        return [tables_by_name[name] for name in tables_by_name]

    result = []
    for f in fields:
        col = _resolve_column(f["field"], tables_by_name)
        expr_name = f.get("expression")

        if expr_name:
            if expr_name not in _ALLOWED_FUNCTIONS:
                raise ValueError(f"Unsupported field expression: {expr_name}")
            node = getattr(func, expr_name)(col)
        else:
            node = col

        if f.get("alias"):
            node = node.label(f["alias"])

        result.append(node)

    return result


def _build_join_condition(on_pairs: dict, tables_by_name: dict) -> ColumnElement:
    conditions = [
        _resolve_column(left, tables_by_name) == _resolve_column(right, tables_by_name)
        for left, right in on_pairs.items()
    ]
    return and_(*conditions)


def _build_filter_condition(f: dict, tables_by_name: dict) -> ColumnElement:
    operator = f["operator"]
    col = _resolve_column(f["field"], tables_by_name)
    value = f["value"]

    if operator in _OPERATOR_BUILDERS:
        return _OPERATOR_BUILDERS[operator](col, value)

    if operator == "in":
        return col.in_(value)

    if operator == "like":
        return col.like(value)

    raise ValueError(f"Unsupported filter operator: {operator}")


def _resolve_column(field: str, tables_by_name: dict) -> ColumnElement:
    """
    "article.id" -> tables_by_name["article"].c.id-equivalent.
    Using column(name) scoped to the right table() object (rather than
    a bare column("article.id")) so SQLAlchemy correctly qualifies it
    in JOINs/WHERE rather than treating the dotted string as one opaque
    column name.
    """
    if "." in field:
        table_name, col_name = field.split(".", 1)
        if table_name not in tables_by_name:
            raise ValueError(f"Unknown table reference in field: {field}")
        return column(col_name, _selectable=tables_by_name[table_name])
    raise ValueError(f"Field reference must be table-qualified: {field}")