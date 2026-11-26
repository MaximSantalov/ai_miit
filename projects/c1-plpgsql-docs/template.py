"""Каркас отчёта по выбранному шаблону."""

import json
from pathlib import Path


SECTION_TITLES = {
    "purpose": "Назначение",
    "logic": "Описание логики",
    "log_control": "Описание логического контроля",
}


def load_templates(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fill_template(facts, template_id, templates, schema):
    spec = templates["templates"].get(template_id)
    if spec is None:
        return {"ok": False, "error": "unknown_template"}

    sections = {}
    for section_id in spec["model_sections"]:
        title = SECTION_TITLES.get(section_id, section_id)
        sections[section_id] = {
            "id": section_id,
            "title": title,
            "text": "",
            "review": "pending",
            "reason": "",
            "unknown_names": [],
        }

    which = "all"
    for block in spec["blocks"]:
        if block["id"] == "tables":
            which = block.get("which", "all")

    tables = []
    for obj in facts["objects"]:
        if obj["defined_here"]:
            continue
        if which == "insert" and "insert" not in obj["actions"]:
            continue
        if which == "insert":
            columns = list(obj.get("insert_columns") or [])
        else:
            columns = [col["name"] for col in schema.get(obj["name"], [])]
        tables.append(
            {
                "name": obj["name"],
                "actions": list(obj["actions"]),
                "columns": columns,
            }
        )
    tables.sort(key=lambda item: item["name"])

    call_example = ""
    return_line = ""
    block_ids = [block["id"] for block in spec["blocks"]]
    if "call_example" in block_ids:
        args = ", ".join(f"<{param['name']} {param['type']}>" for param in facts["params"])
        name = facts["routine"]["name"]
        if facts["routine"]["kind"] == "procedure":
            call_example = f"CALL {name}({args});"
        else:
            call_example = f"SELECT {name}({args});"
        returns = facts["returns"]
        if returns["kind"] == "scalar" and returns["type"]:
            return_line = f"Возвращает {returns['type']}"
        elif returns["kind"] == "table":
            return_line = "Возвращает таблицу"

    return {
        "ok": True,
        "template_id": template_id,
        "template_title": spec["title"],
        "routine": facts["routine"],
        "meta": {
            "github": templates.get("github", ""),
            "developer": templates["developer"],
            "technologist": templates["technologist"],
        },
        "blocks": spec["blocks"],
        "sections": sections,
        "params": facts["params"],
        "checks": facts["checks"],
        "handlers": facts["handlers"],
        "tables": tables,
        "returns": facts["returns"],
        "call_example": call_example,
        "return_line": return_line,
        "steps": facts["steps"],
        "comments": facts["comments"],
        "header_comments": facts["header_comments"],
        "schema_remarks": [],
        "model_remarks": [],
        "close_remarks": [],
        "submission": 0,
        "allowed_words": facts["allowed_words"],
        "fact_ids": facts["fact_ids"],
        "source": facts["source"],
    }
