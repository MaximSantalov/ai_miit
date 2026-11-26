from review import submit_report


def _report():
    return {
        "submission": 0,
        "allowed_words": ["msg_inbox", "wagon_disloc", "proc_accept_disloc_message"],
        "fact_ids": ["c13", "step_1", "chk_1"],
        "sections": {
            "purpose": {
                "id": "purpose",
                "title": "Назначение",
                "text": "",
                "review": "pending",
                "reason": "",
                "unknown_names": [],
            },
            "logic": {
                "id": "logic",
                "title": "Описание логики",
                "text": "",
                "review": "pending",
                "reason": "",
                "unknown_names": [],
            },
        },
        "model_remarks": [],
        "close_remarks": [],
    }


def test_invented_name_is_rejected_and_second_submit_closes_it():
    report = _report()
    first = submit_report(
        report,
        [
            {"id": "purpose", "text": "Пишет в NotARealName."},
            {"id": "logic", "text": "Читает msg_inbox и пишет wagon_disloc."},
        ],
        [],
    )
    assert first["ok"] is False
    assert first["rejected"][0]["id"] == "purpose"
    assert "NotARealName" in first["rejected"][0]["unknown_names"]
    assert report["sections"]["logic"]["review"] == "ok"

    second = submit_report(
        report,
        [{"id": "purpose", "text": "Снова NotARealName."}],
        [],
    )
    assert second["ok"] is True
    assert second["closed"] == ["purpose"]
    assert report["sections"]["purpose"]["review"] == "closed"
    assert report["sections"]["purpose"]["text"] == ""
    assert report["close_remarks"][0]["kind"] == "unknown_name"
    assert report["sections"]["logic"]["review"] == "ok"


def test_unknown_fact_id_is_rejected():
    report = _report()
    result = submit_report(
        report,
        [
            {"id": "purpose", "text": "Принимает сообщение."},
            {"id": "logic", "text": "Читает msg_inbox."},
        ],
        [
            {
                "kind": "comment_contradicts_code",
                "fact_ids": ["c13", "no_such_fact"],
                "text": "Комментарий спорит с шагом.",
            }
        ],
    )
    assert result["ok"] is False
    assert result["bad_remarks"][0]["reason"] == "unknown_fact_ids"
    assert "no_such_fact" in result["bad_remarks"][0]["unknown_fact_ids"]


def test_empty_submission_does_not_count():
    report = _report()
    result = submit_report(report, [], [])
    assert result["error"] == "empty_submission"
    assert report["submission"] == 0
