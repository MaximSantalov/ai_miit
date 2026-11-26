from conftest import PROCEDURES, ROOT, SCHEMA
from parse import parse_procedure
from schema_check import check_schema, load_glossary, load_schema, lookup_glossary, lookup_schema


def test_schema_remarks_match_the_four_files():
    schema = load_schema(SCHEMA)

    facts = parse_procedure(PROCEDURES / "02_register_gu12_order.sql")
    names = [remark["name"] for remark in check_schema(facts, schema)]
    assert names == ["fn_notify_dispatcher"]
    assert "btrim" not in names
    assert "upper" not in names

    facts = parse_procedure(PROCEDURES / "03_build_daily_supply_plan.sql")
    names = [remark["name"] for remark in check_schema(facts, schema)]
    assert "tmp_free_park" not in names

    facts = parse_procedure(PROCEDURES / "04_road_unload_report.sql")
    names = [remark["name"] for remark in check_schema(facts, schema)]
    assert "days" not in names
    assert "fact" not in names
    assert "plan" not in names


def test_lookups():
    glossary = load_glossary(ROOT / "glossary.json")
    found = lookup_glossary(glossary, ["rsv_st_code", "no_such_column"])
    assert found["found"][0]["name"] == "rsv_st_code"
    assert "назначения" in found["found"][0]["description"]
    assert found["not_found"] == ["no_such_column"]

    schema = load_schema(SCHEMA)
    found = lookup_schema(schema, ["wagon_park", "fn_notify_dispatcher"])
    assert found["found"][0]["name"] == "wagon_park"
    column_names = [col["name"] for col in found["found"][0]["columns"]]
    assert "state" in column_names
    assert found["not_found"] == ["fn_notify_dispatcher"]
