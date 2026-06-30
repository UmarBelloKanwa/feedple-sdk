# feedple_sdk/core/ir_builder.py
from sqlalchemy import select, table, column, and_, func
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Select

_ALLOWED_FUNCTIONS = {"count", "sum", "avg", "min", "max"}

_OPERATOR_BUILDERS = {
    "eq": lambda col, val: col == val,
    "=": lambda col, val: col == val,
    "neq": lambda col, val: col != val,
    "!=": lambda col, val: col != val,
    "gt": lambda col, val: col > val,
    ">": lambda col, val: col > val,
    "gte": lambda col, val: col >= val,
    ">=": lambda col, val: col >= val,
    "lt": lambda col, val: col < val,
    "<": lambda col, val: col < val,
    "lte": lambda col, val: col <= val,
    "<=": lambda col, val: col <= val,
}


def build_query_from_ir(ir: dict) -> Select:
    """
    Translates the flat, clause-based SQLIntermediateRepresentation IR schema
    into an executable SQLAlchemy Core Select construct.
    """
    if ir.get("operation") != "query":
        raise NotImplementedError(f"Unsupported IR operation: {ir.get('operation')}")

    # Initialize tables map starting with the primary base FROM table
    base_table_name = ir.get("table")
    if not base_table_name:
        raise ValueError("IR is missing primary 'table'")
        
    tables_by_name = {base_table_name: table(base_table_name)}
    for j in ir.get("joins") or []:
        tables_by_name[j["table"]] = table(j["table"])

    # 1. Build SELECT elements
    select_cols = _build_select_columns(ir.get("fields") or [], tables_by_name)
    stmt = select(*select_cols).select_from(tables_by_name[base_table_name])

    # 2. Build JOIN clauses linearly
    for j in ir.get("joins") or []:
        join_tbl = tables_by_name[j["table"]]
        
        # Build the condition explicitly via on_left and on_right keys
        left_col = _resolve_column(j["on_left"], tables_by_name)
        right_col = _resolve_column(j["on_right"], tables_by_name)
        on_clause = (left_col == right_col)
        
        # Determine join type
        is_outer = j.get("join_type", "INNER").upper() in ("LEFT", "LEFT OUTER")
        stmt = stmt.join(join_tbl, on_clause, isouter=is_outer)

    # 3. Build WHERE clauses (filters)
    filters = ir.get("filters") or []
    if filters:
        stmt = stmt.where(and_(*[_build_filter_condition(f, tables_by_name) for f in filters]))

    # 4. Build GROUP BY clauses
    if ir.get("group_by"):
        group_by = ir["group_by"] if isinstance(ir["group_by"], list) else [ir["group_by"]]
        stmt = stmt.group_by(*[_resolve_column(g, tables_by_name) for g in group_by])

    # 5. Build HAVING clauses (Aggregated filters)
    having_filters = ir.get("having") or []
    if having_filters:
        stmt = stmt.having(and_(*[_build_filter_condition(h, tables_by_name) for h in having_filters]))

    # 6. Build ORDER BY clauses
    if ir.get("order_by"):
        order_by = ir["order_by"] if isinstance(ir["order_by"], list) else [ir["order_by"]]
        stmt = stmt.order_by(*[_resolve_order_by_column(o, tables_by_name) for o in order_by])

    # 7. Apply limits and offsets
    if ir.get("limit") is not None:
        stmt = stmt.limit(int(ir["limit"]))

    if ir.get("offset") is not None:
        stmt = stmt.offset(int(ir["offset"]))

    return stmt


def _build_select_columns(fields: list[dict], tables_by_name: dict) -> list[ColumnElement]:
    if not fields:
        return [tables_by_name[name] for name in tables_by_name]

    result = []
    for f in fields:
        # Corrected key from f["field"] to f["column"]
        col = _resolve_column(f["column"], tables_by_name)
        expr_raw = f.get("expression")

        if expr_raw:
            # Handle case-insensitivity or distinct qualifiers (e.g., "COUNT(DISTINCT)" -> "count")
            expr_clean = expr_raw.lower()
            
            if "count" in expr_clean:
                # If the string contains distinct keywords, handle counting uniquely
                if "distinct" in expr_clean:
                    node = func.count(col.distinct())
                else:
                    node = func.count(col)
            elif expr_clean in _ALLOWED_FUNCTIONS:
                node = getattr(func, expr_clean)(col)
            else:
                raise ValueError(f"Unsupported field expression aggregation: {expr_raw}")
        else:
            node = col

        if f.get("alias"):
            node = node.label(f["alias"])

        result.append(node)

    return result


def _build_filter_condition(f: dict, tables_by_name: dict) -> ColumnElement:
    operator = f["operator"].lower()
    col = _resolve_column(f["column"], tables_by_name)
    value = f["value"]

    if operator in _OPERATOR_BUILDERS:
        return _OPERATOR_BUILDERS[operator](col, value)

    if operator in ("in", "in_"):
        return col.in_(value)

    if operator in ("like", "ilike"):
        if operator == "ilike":
            return col.ilike(value)
        return col.like(value)

    raise ValueError(f"Unsupported filter operator: {operator}")


def _resolve_column(field: str, tables_by_name: dict) -> ColumnElement:
    if "." in field:
        table_name, col_name = field.split(".", 1)
        if table_name not in tables_by_name:
            raise ValueError(f"Unknown table reference in field definition: {field}")
        return column(col_name, _selectable=tables_by_name[table_name])
    
    # Fallback to structural context if no prefix was generated
    return column(field)


def _resolve_order_by_column(order_string: str, tables_by_name: dict) -> ColumnElement:
    """Splits string parameters like 'articles.created_at DESC' into clean columns with modifiers."""
    parts = order_string.strip().split()
    col_ref = parts[0]
    col_element = _resolve_column(col_ref, tables_by_name)
    
    if len(parts) > 1 and parts[1].upper() == "DESC":
        return col_element.desc()
    return col_element.asc()