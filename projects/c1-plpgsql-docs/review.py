"""Проверка текста модели: латинские слова только из исходника."""

import re

COMMON_WORDS = {"sql", "postgresql", "plpgsql", "json"}
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
REMARK_KINDS = {"comment_contradicts_code", "unclear"}


def submit_report(report, sections, remarks):
    """Записать тексты и проверить их. Вторая сдача закрывает то, что снова не прошло."""
    if not isinstance(sections, list):
        sections = []
    if not isinstance(remarks, list):
        remarks = []
    if len(sections) == 0 and len(remarks) == 0:
        return {
            "ok": False,
            "error": "empty_submission",
            "hint": "Передай тексты разделов или замечания. Пустая сдача не считается.",
        }

    report["submission"] = report.get("submission", 0) + 1
    submission = report["submission"]
    last = submission >= 2
    allowed = set(report["allowed_words"])
    known_ids = set(report["fact_ids"])

    incoming = {}
    skipped = []
    for item in sections:
        if not isinstance(item, dict) or "id" not in item:
            continue
        section_id = item["id"]
        if section_id not in report["sections"]:
            skipped.append(section_id)
            continue
        incoming[section_id] = item.get("text") or ""

    accepted = []
    rejected = []
    for section_id, section in report["sections"].items():
        if section["review"] in ("ok", "closed"):
            if section_id in incoming:
                skipped.append(section_id)
            continue
        if section_id not in incoming:
            _reject(section, "no_text", [])
            rejected.append({"id": section_id, "reason": "no_text"})
            continue
        text = incoming[section_id]
        if not str(text).strip():
            _reject(section, "no_text", [])
            rejected.append({"id": section_id, "reason": "no_text"})
            continue
        unknown = unknown_words(text, allowed)
        if unknown:
            _reject(section, "unknown_names", unknown)
            rejected.append(
                {"id": section_id, "reason": "unknown_names", "unknown_names": unknown}
            )
            continue
        section["text"] = str(text).strip()
        section["review"] = "ok"
        section["reason"] = ""
        section["unknown_names"] = []
        accepted.append(section_id)

    bad_remarks = []
    for index, remark in enumerate(remarks):
        problem = _check_remark(remark, known_ids, allowed)
        if problem is None:
            item = {
                "kind": remark["kind"],
                "fact_ids": list(remark["fact_ids"]),
                "text": str(remark["text"]).strip(),
            }
            if item not in report["model_remarks"]:
                report["model_remarks"].append(item)
            continue
        problem["index"] = index
        bad_remarks.append(problem)

    closed = []
    if last:
        for section_id, section in report["sections"].items():
            if section["review"] != "rejected":
                continue
            reason = section.get("reason") or "no_text"
            section["review"] = "closed"
            section["text"] = ""
            kind = "unknown_name" if reason == "unknown_names" else "no_text"
            report["close_remarks"].append(
                {
                    "kind": kind,
                    "section_id": section_id,
                    "text": _close_text(section, kind),
                }
            )
            closed.append(section_id)

    ok = last or (not rejected and not bad_remarks)
    result = {
        "ok": ok,
        "submission": submission,
        "accepted": accepted,
        "rejected": rejected,
        "bad_remarks": bad_remarks,
        "skipped": skipped,
        "closed": closed,
    }
    if ok:
        result["hint"] = "Проверка закончена."
    else:
        result["hint"] = (
            "Исправь разделы из rejected и замечания из bad_remarks и сдай ещё раз."
        )
    return result


def unknown_words(text, allowed):
    found = []
    seen = set()
    for word in WORD_RE.findall(str(text)):
        low = word.lower()
        if low in allowed or low in COMMON_WORDS:
            continue
        if low in seen:
            continue
        seen.add(low)
        found.append(word)
    return found


def _reject(section, reason, unknown):
    section["review"] = "rejected"
    section["reason"] = reason
    section["unknown_names"] = unknown
    section["text"] = ""


def _check_remark(remark, known_ids, allowed):
    if not isinstance(remark, dict):
        return {"reason": "unknown_kind"}
    if remark.get("kind") not in REMARK_KINDS:
        return {"reason": "unknown_kind"}
    fact_ids = remark.get("fact_ids") or []
    if not isinstance(fact_ids, list):
        fact_ids = []
    missing = [fact_id for fact_id in fact_ids if fact_id not in known_ids]
    if not fact_ids or missing:
        return {"reason": "unknown_fact_ids", "unknown_fact_ids": missing}
    text = remark.get("text") or ""
    unknown = unknown_words(text, allowed)
    if not str(text).strip() or unknown:
        return {"reason": "unknown_names", "unknown_names": unknown}
    return None


def _close_text(section, kind):
    title = section.get("title") or section.get("id")
    if kind == "no_text":
        return f"Раздел «{title}» закрыт: текст не сдан."
    return f"Раздел «{title}» закрыт: в тексте есть имена, которых нет в коде."
