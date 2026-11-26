"""Разбор одной процедуры или функции plpgsql в факты."""

import re
from pathlib import Path

from pglast import parse_plpgsql, parse_sql
from pglast.ast import Node

# Имена, которые пишет сам PostgreSQL. Их нет в схеме учебной базы,
# и замечание «внешняя зависимость» по ним не нужно.
BUILTINS = {
    "abs",
    "array_agg",
    "avg",
    "btrim",
    "ceil",
    "clock_timestamp",
    "coalesce",
    "concat",
    "count",
    "current_date",
    "current_timestamp",
    "date_part",
    "date_trunc",
    "dense_rank",
    "extract",
    "floor",
    "format",
    "generate_series",
    "greatest",
    "json_agg",
    "jsonb_agg",
    "jsonb_build_object",
    "least",
    "left",
    "length",
    "lower",
    "lpad",
    "ltrim",
    "max",
    "md5",
    "min",
    "mod",
    "now",
    "nullif",
    "overlay",
    "position",
    "power",
    "rank",
    "regexp_replace",
    "replace",
    "right",
    "round",
    "row_number",
    "rpad",
    "rtrim",
    "split_part",
    "string_agg",
    "substring",
    "sum",
    "to_char",
    "to_date",
    "to_number",
    "trim",
    "unnest",
    "upper",
    "width_bucket",
}

TYPE_NAMES = {
    "int2": "smallint",
    "int4": "integer",
    "int8": "bigint",
    "float4": "real",
    "float8": "double precision",
    "bool": "boolean",
}

# RAISE EXCEPTION в дереве plpgsql приходит с этим уровнем.
ERROR_LEVEL = 21
NOTICE_LEVEL = 18


def parse_procedure(path):
    """Прочитать файл и вернуть факты. При ошибке ok=False."""
    sql = Path(path).read_text(encoding="utf-8")
    try:
        facts = _parse_text(sql)
    except Exception:
        return {"ok": False, "error": "parse_error"}
    if facts is None:
        return {"ok": False, "error": "not_one_routine"}
    facts["ok"] = True
    return facts


def _parse_text(sql):
    tree = parse_sql(sql)
    creates = []
    for raw in tree:
        if type(raw.stmt).__name__ == "CreateFunctionStmt":
            creates.append(raw.stmt)
    if len(creates) != 1:
        return None

    stmt = creates[0]
    body = _body_text(stmt)
    start_line = _body_start_line(sql, body)
    create_line = _create_line(sql)

    routine_name = stmt.funcname[-1].sval
    kind = "procedure" if stmt.is_procedure else "function"
    params = []
    return_columns = []
    for param in stmt.parameters or []:
        mode = param.mode.value if param.mode is not None else "i"
        item = {"name": param.name, "type": _type_name(param.argType)}
        if mode == "t":
            return_columns.append(item)
        elif mode == "o":
            return_columns.append(item)
        else:
            item["comment"] = ""
            params.append(item)

    returns = _returns(stmt, return_columns)
    comments = _comments(sql)
    header = [c for c in comments if c["line"] < create_line]

    bag = {
        "steps": [],
        "checks": [],
        "handlers": [],
    }
    local_names = set()
    funcs = parse_plpgsql(sql)
    if len(funcs) != 1:
        return None
    function = funcs[0]["PLpgSQL_function"]
    _cursors(function.get("datums") or [], start_line, bag, local_names)
    _walk(function.get("action"), start_line, bag, local_names)

    steps = _with_ids(bag["steps"], "step")
    checks = _with_ids(bag["checks"], "chk")
    handlers = _with_ids(bag["handlers"], "hnd")
    _link_comments(steps, comments, create_line)

    objects = _objects(steps)
    calls = _calls(steps)
    fact_ids = [c["id"] for c in comments]
    fact_ids += [s["id"] for s in steps]
    fact_ids += [c["id"] for c in checks]
    fact_ids += [h["id"] for h in handlers]

    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sql)
    allowed = sorted({word.lower() for word in words})

    return {
        "routine": {"kind": kind, "name": routine_name},
        "params": params,
        "returns": returns,
        "header_comments": header,
        "comments": comments,
        "steps": steps,
        "checks": checks,
        "handlers": handlers,
        "objects": objects,
        "calls": calls,
        "fact_ids": fact_ids,
        "allowed_words": allowed,
        "source": sql,
    }


def _body_text(stmt):
    for option in stmt.options or []:
        if option.defname == "as":
            arg = option.arg
            if isinstance(arg, tuple):
                return arg[0].sval
            return arg.sval
    return ""


def _body_start_line(sql, body):
    """Номер строки файла, с которой pglast считает lineno тела."""
    if not body:
        return 1
    idx = sql.find(body)
    if idx < 0:
        return 1
    return sql[:idx].count("\n") + 1


def _create_line(sql):
    for number, line in enumerate(sql.splitlines(), start=1):
        if line.strip().lower().startswith("create"):
            return number
    return 1


def _file_line(start_line, lineno):
    if not lineno:
        return None
    return start_line + lineno - 1


def _type_name(type_node):
    if type_node is None or not type_node.names:
        return ""
    raw = type_node.names[-1].sval
    return TYPE_NAMES.get(raw, raw)


def _returns(stmt, return_columns):
    if stmt.is_procedure:
        return {"kind": "none", "type": "", "columns": []}
    if return_columns:
        return {"kind": "table", "type": "", "columns": return_columns}
    return {"kind": "scalar", "type": _type_name(stmt.returnType), "columns": []}


def _comments(sql):
    found = []
    for number, line in enumerate(sql.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("--"):
            found.append(
                {
                    "id": f"c{number}",
                    "line": number,
                    "text": stripped[2:].strip(),
                }
            )
    return found


def _with_ids(items, prefix):
    items.sort(key=lambda item: (item.get("line") or 0, item.get("_order", 0)))
    for index, item in enumerate(items, start=1):
        item["id"] = f"{prefix}_{index}"
        item.pop("_order", None)
    return items


def _link_comments(steps, comments, create_line):
    """Комментарий над шагом: ближайший сверху, между ними нет другого шага.

    Комментарии до CREATE остаются шапкой и к шагам не клеятся.
    """
    body_comments = [c for c in comments if c["line"] > create_line]
    body_comments.sort(key=lambda c: c["line"])
    for step in steps:
        step["comment_id"] = ""
        step["comment_text"] = ""
        above = [c for c in body_comments if c["line"] < step["line"]]
        if not above:
            continue
        nearest = above[-1]
        between = [
            other
            for other in steps
            if nearest["line"] < other["line"] < step["line"]
        ]
        if not between:
            step["comment_id"] = nearest["id"]
            step["comment_text"] = nearest["text"]


def _objects(steps):
    found = {}
    for step in steps:
        for table in step.get("tables") or []:
            name = table["name"]
            if name not in found:
                found[name] = {
                    "name": name,
                    "actions": [],
                    "defined_here": True,
                    "line": step["line"],
                    "insert_columns": [],
                }
            item = found[name]
            item["defined_here"] = item["defined_here"] and table["defined_here"]
            if table["action"] not in item["actions"]:
                item["actions"].append(table["action"])
            for column in table.get("columns") or []:
                if column not in item["insert_columns"]:
                    item["insert_columns"].append(column)
    return list(found.values())


def _calls(steps):
    found = []
    seen = set()
    for step in steps:
        for name in step.get("calls") or []:
            if name in seen or name in BUILTINS:
                continue
            seen.add(name)
            found.append({"name": name, "line": step["line"]})
    return found


def _cursors(datums, start_line, bag, local_names):
    for index, datum in enumerate(datums):
        kind, body = _stmt_kind(datum)
        if body is None or not body.get("cursor_explicit_expr"):
            continue
        query = _query_of(body.get("cursor_explicit_expr"))
        line = _file_line(start_line, body.get("lineno"))
        _add_sql_step(query, line, index, bag, local_names)


def _walk(node, start_line, bag, local_names):
    if isinstance(node, list):
        for item in node:
            _walk(item, start_line, bag, local_names)
        return
    kind, body = _stmt_kind(node)
    if kind is None or not isinstance(body, dict):
        return

    if kind == "PLpgSQL_stmt_block":
        _walk(body.get("body"), start_line, bag, local_names)
        _handlers(body.get("exceptions"), start_line, bag, local_names)
        return

    if kind == "PLpgSQL_stmt_if":
        _walk_if(body, start_line, bag, local_names)
        return

    if kind in ("PLpgSQL_stmt_execsql", "PLpgSQL_stmt_return_query"):
        query = _query_of(body.get("sqlstmt") or body.get("query") or body)
        line = _file_line(start_line, body.get("lineno"))
        _add_sql_step(query, line, body.get("lineno") or 0, bag, local_names)
        return

    if kind == "PLpgSQL_stmt_perform":
        query = _query_of(body.get("expr"))
        line = _file_line(start_line, body.get("lineno"))
        _add_sql_step(query, line, body.get("lineno") or 0, bag, local_names)
        return

    if kind == "PLpgSQL_stmt_raise":
        if body.get("elog_level") == NOTICE_LEVEL:
            bag["steps"].append(
                {
                    "line": _file_line(start_line, body.get("lineno")),
                    "_order": body.get("lineno") or 0,
                    "kind": "notice",
                    "message": body.get("message") or "",
                    "tables": [],
                    "order_by": [],
                    "calls": [],
                    "created": [],
                }
            )
        return

    for value in body.values():
        if isinstance(value, list):
            _walk(value, start_line, bag, local_names)


def _walk_if(body, start_line, bag, local_names):
    _branch(
        body.get("lineno"),
        body.get("cond"),
        body.get("then_body") or [],
        start_line,
        bag,
        local_names,
    )
    for elsif in body.get("elsif_list") or []:
        _kind, branch = _stmt_kind(elsif)
        if not isinstance(branch, dict):
            continue
        _branch(
            branch.get("lineno"),
            branch.get("cond"),
            branch.get("stmts") or [],
            start_line,
            bag,
            local_names,
        )
    _walk(body.get("else_body"), start_line, bag, local_names)


def _branch(lineno, cond, stmts, start_line, bag, local_names):
    for stmt in stmts:
        kind, body = _stmt_kind(stmt)
        if kind != "PLpgSQL_stmt_raise" or not isinstance(body, dict):
            continue
        if body.get("elog_level") != ERROR_LEVEL:
            continue
        bag["checks"].append(
            {
                "line": _file_line(start_line, body.get("lineno")),
                "_order": body.get("lineno") or 0,
                "condition": _query_of(cond),
                "message": body.get("message") or "",
                "errcode": _errcode(body),
            }
        )
    # В условии IF бывает вложенный SELECT. Его таблицы тоже нужны.
    cond_text = _query_of(cond)
    if any(word in cond_text.lower() for word in ("select", "insert", "update", "delete")):
        _add_sql_step(cond_text, _file_line(start_line, lineno), lineno or 0, bag, local_names)
    _walk(stmts, start_line, bag, local_names)


def _handlers(exc_node, start_line, bag, local_names):
    kind, block = _stmt_kind(exc_node)
    if not isinstance(block, dict):
        return
    for item in block.get("exc_list") or []:
        _ekind, exc = _stmt_kind(item)
        if not isinstance(exc, dict):
            continue
        conditions = []
        for cond in exc.get("conditions") or []:
            _ckind, cond_body = _stmt_kind(cond)
            if isinstance(cond_body, dict) and cond_body.get("condname"):
                conditions.append(cond_body["condname"])
        actions = []
        line = None
        for stmt in exc.get("action") or []:
            text = _summarize(stmt)
            if text:
                actions.append(text)
            _skind, stmt_body = _stmt_kind(stmt)
            if line is None and isinstance(stmt_body, dict) and stmt_body.get("lineno"):
                line = _file_line(start_line, stmt_body["lineno"])
        bag["handlers"].append(
            {
                "line": line,
                "_order": line or 0,
                "conditions": conditions,
                "actions": actions,
            }
        )
        _walk(exc.get("action"), start_line, bag, local_names)


def _summarize(stmt):
    kind, body = _stmt_kind(stmt)
    if not isinstance(body, dict):
        return ""
    if kind == "PLpgSQL_stmt_execsql":
        return " ".join(_query_of(body.get("sqlstmt")).split())[:180]
    if kind == "PLpgSQL_stmt_raise":
        return "RAISE " + (body.get("message") or "")
    return ""


def _add_sql_step(query, line, order, bag, local_names):
    info = _read_sql(query)
    for name in info["created"]:
        local_names.add(name)
    tables = []
    for table in info["tables"]:
        defined = table["defined_here"] or table["name"] in local_names
        tables.append(
            {
                "name": table["name"],
                "action": table["action"],
                "defined_here": defined,
                "columns": table.get("columns") or [],
            }
        )
    bag["steps"].append(
        {
            "line": line,
            "_order": order,
            "kind": "sql",
            "tables": tables,
            "order_by": info["order_by"],
            "calls": info["calls"],
            "created": info["created"],
            "message": "",
        }
    )


def _read_sql(query):
    """Достать таблицы, вызовы и сортировку из одного SQL-текста."""
    empty = {"tables": [], "calls": [], "order_by": [], "created": []}
    text = (query or "").strip().rstrip(";")
    if not text:
        return empty
    head = text.lstrip()[:20].upper()
    try:
        if head.startswith(("SELECT", "INSERT", "UPDATE", "DELETE", "WITH", "CREATE")):
            tree = parse_sql(text)
        else:
            tree = parse_sql(f"SELECT 1 WHERE ({text})")
    except Exception:
        return empty

    ctes = set()
    created = []
    raw_tables = []
    calls = []
    order_by = []

    def walk(node, ancestors):
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item, ancestors)
            return
        if not isinstance(node, Node):
            return
        name = type(node).__name__
        if name == "CommonTableExpr" and node.ctename:
            ctes.add(node.ctename)
        elif name == "CreateTableAsStmt" and node.into and node.into.rel:
            created.append(node.into.rel.relname)
        elif name == "RangeVar":
            if not any(type(anc).__name__ == "IntoClause" for anc in ancestors):
                raw_tables.append((_table_action(node, ancestors), node.relname))
        elif name == "FuncCall" and node.funcname:
            func_name = node.funcname[-1].sval.lower()
            if func_name not in BUILTINS:
                calls.append(func_name)
        elif name == "SortBy":
            column = _column_name(node.node)
            if column and column not in order_by:
                order_by.append(column)
        elif name == "InsertStmt" and node.relation is not None:
            columns = []
            for col in node.cols or []:
                if getattr(col, "name", None):
                    columns.append(col.name)
            raw_tables.append(("insert", node.relation.relname, columns))
        for attr in node:
            walk(getattr(node, attr), ancestors + [node])

    for raw in tree:
        walk(raw.stmt, [])

    local = set(ctes) | set(created)
    tables = []
    seen = set()
    insert_columns = {}
    for item in raw_tables:
        if len(item) == 3:
            action, relname, columns = item
            insert_columns.setdefault(relname, [])
            for column in columns:
                if column not in insert_columns[relname]:
                    insert_columns[relname].append(column)
        else:
            action, relname = item
        key = (relname, action)
        if key in seen:
            continue
        seen.add(key)
        tables.append(
            {
                "name": relname,
                "action": action,
                "defined_here": relname in local,
                "columns": insert_columns.get(relname, []),
            }
        )
    for table in tables:
        if table["name"] in insert_columns:
            table["columns"] = insert_columns[table["name"]]
    return {
        "tables": tables,
        "calls": calls,
        "order_by": order_by,
        "created": created,
    }


def _table_action(node, ancestors):
    for anc in reversed(ancestors):
        name = type(anc).__name__
        if name == "InsertStmt" and anc.relation is node:
            return "insert"
        if name == "UpdateStmt" and getattr(anc, "relation", None) is node:
            return "update"
        if name == "DeleteStmt" and getattr(anc, "relation", None) is node:
            return "delete"
    return "select"


def _column_name(node):
    if node is None or type(node).__name__ != "ColumnRef":
        return ""
    parts = []
    for field in node.fields or []:
        if hasattr(field, "sval"):
            parts.append(field.sval)
    if not parts:
        return ""
    return parts[-1]


def _stmt_kind(node):
    if isinstance(node, dict) and len(node) == 1:
        key = next(iter(node))
        if key.startswith("PLpgSQL_"):
            return key, node[key]
    return None, None


def _query_of(node):
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        query = node.get("query")
        if isinstance(query, str):
            return query
        for value in node.values():
            found = _query_of(value)
            if found:
                return found
    if isinstance(node, list):
        for item in node:
            found = _query_of(item)
            if found:
                return found
    return ""


def _errcode(raise_body):
    for option in raise_body.get("options") or []:
        _kind, body = _stmt_kind(option)
        if not isinstance(body, dict):
            continue
        if body.get("opt_type") != 0:
            continue
        return _plain(_query_of(body.get("expr")))
    return ""


def _plain(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value
