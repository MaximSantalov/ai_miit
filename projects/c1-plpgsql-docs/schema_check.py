"""Схема базы, глоссарий и замечания о чужих объектах."""

import json
from pathlib import Path

from pglast import parse_sql
from pglast.ast import ColumnDef

from parse import _type_name


def load_schema(path):
    text = Path(path).read_text(encoding="utf-8")
    tables = {}
    for raw in parse_sql(text):
        stmt = raw.stmt
        if type(stmt).__name__ != "CreateStmt":
            continue
        columns = []
        for elt in stmt.tableElts or []:
            if isinstance(elt, ColumnDef):
                columns.append({"name": elt.colname, "type": _type_name(elt.typeName)})
        tables[stmt.relation.relname] = columns
    return tables


def load_glossary(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_schema(facts, schema):
    """Таблицы и вызовы, которых нет в схеме.

    Временные таблицы, CTE и встроенные функции сюда уже не попадают:
    парсер помечает их отдельно и не кладёт встроенные имена в calls.
    """
    remarks = []
    known = set(schema)
    for obj in facts["objects"]:
        if obj["defined_here"]:
            continue
        if obj["name"] in known:
            continue
        remarks.append(
            {
                "kind": "external_dependency",
                "name": obj["name"],
                "line": obj.get("line"),
                "text": f"В схеме нет таблицы {obj['name']}.",
            }
        )
    for call in facts["calls"]:
        remarks.append(
            {
                "kind": "external_dependency",
                "name": call["name"],
                "line": call.get("line"),
                "text": f"В схеме нет функции {call['name']}.",
            }
        )
    return remarks


def lookup_glossary(glossary, names):
    found = []
    not_found = []
    by_lower = {name.lower(): name for name in glossary}
    for name in names or []:
        key = by_lower.get(str(name).lower())
        if key is None:
            not_found.append(name)
        else:
            found.append({"name": key, "description": glossary[key]})
    return {"ok": True, "found": found, "not_found": not_found}


def lookup_schema(schema, names):
    found = []
    not_found = []
    by_lower = {name.lower(): name for name in schema}
    for name in names or []:
        key = by_lower.get(str(name).lower())
        if key is None:
            not_found.append(name)
            continue
        columns = []
        for col in schema[key]:
            columns.append({"name": col["name"], "type": col["type"]})
        found.append({"name": key, "kind": "table", "columns": columns})
    return {"ok": True, "found": found, "not_found": not_found}
