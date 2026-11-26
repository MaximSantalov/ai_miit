"""Запуск: разбор, каркас, цикл модели, документ."""

import json
from datetime import datetime
from pathlib import Path

from agent import run_agent
from build_docx import build_docx
from parse import parse_procedure
from schema_check import check_schema, load_glossary, load_schema
from template import fill_template, load_templates

ROOT = Path(__file__).resolve().parent


def run(sql_path, template_id, run_dir=None, chat=None):
    facts = parse_procedure(sql_path)
    if not facts["ok"]:
        return {
            "ok": False,
            "error": facts["error"],
            "message": _parse_message(facts["error"]),
        }

    schema = load_schema(ROOT / "data" / "schema.sql")
    glossary = load_glossary(ROOT / "glossary.json")
    templates = load_templates(ROOT / "templates.json")
    report = fill_template(facts, template_id, templates, schema)
    if not report["ok"]:
        return {
            "ok": False,
            "error": report["error"],
            "message": "Неизвестный шаблон.",
        }
    report["schema_remarks"] = check_schema(facts, schema)

    if run_dir is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_dir = ROOT / "runs" / f"{stamp}_{facts['routine']['name']}"
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    _dump(run_dir / "facts.json", _facts_for_disk(facts))
    if chat is not None:
        agent_result = run_agent(
            report,
            schema,
            glossary,
            chat,
            run_dir / "log.jsonl",
        )
        _dump(run_dir / "report.json", _report_for_disk(report))
        if not agent_result["ok"]:
            return {
                "ok": False,
                "error": "not_built",
                "message": "отчёт не собран",
                "run_dir": str(run_dir),
                "report": report,
            }
    else:
        _dump(run_dir / "report.json", _report_for_disk(report))

    docx_path = run_dir / "report.docx"
    build_docx(report, docx_path)
    return {
        "ok": True,
        "docx_path": str(docx_path),
        "facts_path": str(run_dir / "facts.json"),
        "run_dir": str(run_dir),
        "report": report,
        "message": "",
    }


def _parse_message(error):
    if error == "not_one_routine":
        return "В файле должна быть одна процедура или функция."
    return "Код не разобран."


def _facts_for_disk(facts):
    saved = dict(facts)
    saved.pop("source", None)
    return saved


def _report_for_disk(report):
    saved = dict(report)
    saved.pop("source", None)
    saved.pop("allowed_words", None)
    return saved


def _dump(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
