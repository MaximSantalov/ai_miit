from conftest import PROCEDURES
from parse import parse_procedure


def _facts(name):
    return parse_procedure(PROCEDURES / name)


def test_procedure_names():
    first = _facts("01_accept_disloc_message.sql")
    assert first["ok"] is True
    assert first["routine"] == {"kind": "procedure", "name": "proc_accept_disloc_message"}
    assert first["params"] == [{"name": "p_msg_id", "type": "bigint", "comment": ""}]
    assert first["returns"]["kind"] == "none"


def test_03_comment_sits_above_cursor():
    facts = _facts("03_build_daily_supply_plan.sql")
    linked = [step for step in facts["steps"] if step["comment_id"] == "c13"]
    assert len(linked) == 1
    step = linked[0]
    assert step["line"] == 14
    assert step["order_by"] == ["created_at"]
    assert any(table["name"] == "gu12_order" for table in step["tables"])
    assert "приоритета клиента" in step["comment_text"]


def test_01_handlers_and_raises():
    facts = _facts("01_accept_disloc_message.sql")
    codes = [check["errcode"] for check in facts["checks"]]
    assert "check_violation" in codes
    assert "not_null_violation" in codes
    messages = " ".join(check["message"] for check in facts["checks"])
    assert "Некорректный номер вагона" in messages
    conditions = []
    for handler in facts["handlers"]:
        conditions.extend(handler["conditions"])
    assert "check_violation" in conditions
    assert "others" in conditions
    names = [obj["name"] for obj in facts["objects"] if not obj["defined_here"]]
    assert "ref_station" in names


def test_02_external_call_and_nine_checks():
    facts = _facts("02_register_gu12_order.sql")
    assert facts["routine"]["kind"] == "function"
    assert facts["returns"] == {"kind": "scalar", "type": "bigint", "columns": []}
    codes = [check["errcode"] for check in facts["checks"]]
    for code in ("P0001", "P0002", "P0003", "P0004", "P0005", "P0006", "P0007", "P0008"):
        assert code in codes
    assert "unique_violation" in codes
    assert [call["name"] for call in facts["calls"]] == ["fn_notify_dispatcher"]
    assert all(call["name"] not in ("btrim", "upper") for call in facts["calls"])


def test_04_return_table():
    facts = _facts("04_road_unload_report.sql")
    columns = [col["name"] for col in facts["returns"]["columns"]]
    assert facts["returns"]["kind"] == "table"
    assert columns == ["st_code", "st_name", "fact_wagons", "plan_wagons", "deviation_pct"]
    local = [obj["name"] for obj in facts["objects"] if obj["defined_here"]]
    assert "days" in local
    assert "fact" in local
    assert "plan" in local
    assert len(facts["checks"]) == 3


def test_03_temp_table_is_local():
    facts = _facts("03_build_daily_supply_plan.sql")
    local = [obj["name"] for obj in facts["objects"] if obj["defined_here"]]
    assert "tmp_free_park" in local
    assert len(facts["checks"]) == 1
    assert "прошедшую дату" in facts["checks"][0]["message"]
