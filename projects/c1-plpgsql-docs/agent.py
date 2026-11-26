"""Цикл модели: три инструмента и не больше десяти обращений."""

import json
import os

from review import submit_report
from schema_check import lookup_glossary, lookup_schema

MAX_CALLS = 10

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_glossary",
            "description": "Узнать смысл колонок. Вызывай, когда из имени неясно, что в колонке лежит. Имена передавай списком.",
            "parameters": {
                "type": "object",
                "properties": {
                    "names": {
                        "type": "array",
                        "items": {"type": "string"},
                    }
                },
                "required": ["names"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_schema",
            "description": "Посмотреть колонки таблицы в схеме базы. Если объекта в схеме нет, он попадёт в not_found.",
            "parameters": {
                "type": "object",
                "properties": {
                    "names": {
                        "type": "array",
                        "items": {"type": "string"},
                    }
                },
                "required": ["names"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_report",
            "description": "Сдать тексты разделов и замечания. Проверку делает код. После отказа исправь только отклонённое и сдай ещё раз. Сдач две.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sections": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "text": {"type": "string"},
                            },
                            "required": ["id", "text"],
                        },
                    },
                    "remarks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {
                                    "type": "string",
                                    "enum": ["comment_contradicts_code", "unclear"],
                                },
                                "fact_ids": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "text": {"type": "string"},
                            },
                            "required": ["kind", "fact_ids", "text"],
                        },
                    },
                },
                "required": ["sections", "remarks"],
            },
        },
    },
]


def system_prompt(report):
    section_ids = ", ".join(report["sections"].keys())
    return (
        "Ты пишешь разделы технического отчёта по одной программе plpgsql. Пиши по-русски.\n\n"
        f"Заполни только разделы: {section_ids}. "
        "Остальные блоки отчёта собирает программа, их не пиши.\n\n"
        "Инструменты:\n"
        "- lookup_glossary — смысл колонки, если из имени он не читается. Передавай имена списком.\n"
        "- lookup_schema — колонки таблицы, если без них шаг не объяснить.\n"
        "- submit_report — сдать тексты разделов и замечания.\n\n"
        "Правила приёмки. Их проверяет программа, не ты:\n"
        "- Латинское слово в тексте должно встречаться в исходнике.\n"
        "- Имя, которое ты увидел только в ответе lookup_glossary или lookup_schema, в текст не переноси.\n"
        "- У каждого раздела из списка должен быть непустой текст.\n"
        "- Если комментарий над шагом спорит с этим шагом, добавь замечание "
        "kind comment_contradicts_code и укажи id комментария и id шага в fact_ids. "
        "Если такого спора нет, передай remarks пустым списком.\n"
        "- После отказа исправь только отклонённые разделы и сдай ещё раз. Сдач две.\n\n"
        "Когда тексты готовы, вызови submit_report."
    )


def user_prompt(report):
    lines = []
    numbered = []
    for number, line in enumerate(report["source"].splitlines(), start=1):
        numbered.append(f"{number:4}|{line}")
    lines.append(f"Шаблон: {report['template_title']}.")
    lines.append("Разделы для сдачи: " + ", ".join(report["sections"].keys()) + ".")
    lines.append("")
    lines.append("Комментарии до CREATE:")
    if report["header_comments"]:
        for comment in report["header_comments"]:
            lines.append(f"- {comment['id']}, строка {comment['line']}: {comment['text']}")
    else:
        lines.append("- нет")
    lines.append("")
    lines.append("Шаги разбора:")
    lines.append(_steps_text(report["steps"]))
    lines.append("")
    lines.append("Проверки RAISE EXCEPTION:")
    if report["checks"]:
        for check in report["checks"]:
            lines.append(
                f"- {check['id']}, строка {check['line']}, код {check['errcode'] or '—'}: "
                f"{check['condition']} → {check['message']}"
            )
    else:
        lines.append("- нет")
    lines.append("")
    lines.append("Обработчики EXCEPTION:")
    if report["handlers"]:
        for handler in report["handlers"]:
            names = ", ".join(handler["conditions"])
            lines.append(f"- {handler['id']}, строка {handler['line']}: WHEN {names}")
    else:
        lines.append("- нет")
    lines.append("")
    lines.append("Замечания сверки со схемой:")
    if report["schema_remarks"]:
        for remark in report["schema_remarks"]:
            lines.append(f"- {remark['text']}")
    else:
        lines.append("- нет")
    lines.append("")
    lines.append("Текст процедуры:")
    lines.append("\n".join(numbered))
    return "\n".join(lines)


def run_agent(report, schema, glossary, chat, log_path, max_calls=MAX_CALLS):
    messages = [
        {"role": "system", "content": system_prompt(report)},
        {"role": "user", "content": user_prompt(report)},
    ]
    plain_replies = 0
    calls = 0
    finished = False

    while calls < max_calls and not finished:
        answer = chat(messages, TOOLS)
        calls += 1
        tool_calls = answer.get("tool_calls") or []
        _log(
            log_path,
            {
                "kind": "model",
                "call": calls,
                "content": answer.get("content") or "",
                "tool_calls": [
                    {"name": item["name"], "arguments": item.get("arguments")}
                    for item in tool_calls
                ],
            },
        )
        if not tool_calls:
            plain_replies += 1
            messages.append({"role": "assistant", "content": answer.get("content") or ""})
            if plain_replies >= 2:
                break
            messages.append(
                {
                    "role": "user",
                    "content": "Отчёт не сдан, вызови submit_report.",
                }
            )
            continue

        messages.append(
            {
                "role": "assistant",
                "content": answer.get("content") or None,
                "tool_calls": [
                    {
                        "id": item["id"],
                        "type": "function",
                        "function": {
                            "name": item["name"],
                            "arguments": json.dumps(
                                item.get("arguments") or {},
                                ensure_ascii=False,
                            ),
                        },
                    }
                    for item in tool_calls
                ],
            }
        )
        for item in tool_calls:
            result = dispatch(item, report, schema, glossary)
            _log(log_path, {"kind": "tool", "name": item["name"], "result": result})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": item["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            if item["name"] == "submit_report" and result.get("ok") and not result.get("error"):
                finished = True

    if finished:
        return {"ok": True, "message": "", "calls": calls}
    return {"ok": False, "message": "отчёт не собран", "calls": calls}


def dispatch(tool_call, report, schema, glossary):
    name = tool_call.get("name")
    args = tool_call.get("arguments")
    if not isinstance(args, dict) or "_raw" in args:
        return {
            "ok": False,
            "error": "bad_arguments",
            "hint": "Аргументы инструмента должны быть объектом JSON.",
        }
    if name == "lookup_glossary":
        return lookup_glossary(glossary, args.get("names") or [])
    if name == "lookup_schema":
        return lookup_schema(schema, args.get("names") or [])
    if name == "submit_report":
        return submit_report(
            report,
            args.get("sections") or [],
            args.get("remarks") or [],
        )
    return {
        "ok": False,
        "error": "unknown_tool",
        "hint": "Доступны lookup_glossary, lookup_schema и submit_report.",
    }


def make_deepseek_chat():
    """Клиент DeepSeek. Ключ берётся из DEEPSEEK_API_KEY, в форму его не вводят."""
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ["DEEPSEEK_API_KEY"],
        base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
    )
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

    def chat(messages, tools):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
        )
        message = response.choices[0].message
        tool_calls = []
        for tool_call in message.tool_calls or []:
            raw = tool_call.function.arguments or "{}"
            try:
                arguments = json.loads(raw)
            except json.JSONDecodeError:
                arguments = {"_raw": raw}
            tool_calls.append(
                {
                    "id": tool_call.id,
                    "name": tool_call.function.name,
                    "arguments": arguments,
                }
            )
        return {"content": message.content or "", "tool_calls": tool_calls}

    return chat


def _steps_text(steps):
    rows = []
    for step in steps:
        tables = []
        for table in step.get("tables") or []:
            mark = ""
            if table.get("defined_here"):
                mark = ", своя"
            tables.append(f"{table['action']} {table['name']}{mark}")
        rows.append(
            {
                "id": step["id"],
                "line": step["line"],
                "kind": step["kind"],
                "tables": tables,
                "order_by": step.get("order_by") or [],
                "created": step.get("created") or [],
                "calls": step.get("calls") or [],
                "comment_id": step.get("comment_id") or "",
                "comment_text": step.get("comment_text") or "",
                "message": step.get("message") or "",
            }
        )
    return json.dumps(rows, ensure_ascii=False, indent=2)


def _log(path, event):
    with open(path, "a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(event, ensure_ascii=False) + "\n")
