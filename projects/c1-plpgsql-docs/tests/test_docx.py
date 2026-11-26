from docx import Document

from conftest import PROCEDURES
from pipeline import run


def _text(path):
    doc = Document(path)
    paragraphs = {paragraph._element: paragraph for paragraph in doc.paragraphs}
    tables = {table._element: table for table in doc.tables}
    parts = []
    for child in doc.element.body:
        if child in paragraphs:
            parts.append(paragraphs[child].text)
        elif child in tables:
            for row in tables[child].rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def test_load_docx_has_errors_without_model(tmp_path):
    result = run(
        PROCEDURES / "01_accept_disloc_message.sql",
        "load",
        run_dir=tmp_path,
        chat=None,
    )
    assert result["ok"] is True
    text = _text(result["docx_path"])
    assert "proc_accept_disloc_message" in text
    assert "Иванов А.С." in text
    assert "Смирнова Е.В." in text
    assert "p_msg_id" in text
    assert "Некорректный номер вагона" in text
    assert "check_violation" in text
    assert "WHEN others" in text
    assert "msg_inbox" in text
    assert "текст не сдан" in text


def test_unload_docx_has_output_columns(tmp_path):
    result = run(
        PROCEDURES / "04_road_unload_report.sql",
        "unload",
        run_dir=tmp_path,
        chat=None,
    )
    text = _text(result["docx_path"])
    assert "fact_wagons" in text
    assert "deviation_pct" in text
    assert "Выходные данные" in text
    assert "Период длиннее 92 дней" in text
    assert "days" not in text.split("Используемые таблицы")[-1].split("Выходные данные")[0]


def test_log_control_docx_has_call_and_inserts(tmp_path):
    result = run(
        PROCEDURES / "02_register_gu12_order.sql",
        "log_control",
        run_dir=tmp_path,
        chat=None,
    )
    text = _text(result["docx_path"])
    assert "fn_register_gu12_order" in text
    assert "Возвращает bigint" in text
    assert "gu12_order" in text
    assert "gu12_order_hist" in text
    assert "В схеме нет функции fn_notify_dispatcher." in text
    assert "ref_client" not in text
