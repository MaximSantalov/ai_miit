"""Форма: файл .sql, тип шаблона, скачивание отчёта."""

import os
import tempfile
from pathlib import Path

import streamlit as st

from agent import make_deepseek_chat
from pipeline import run

TEMPLATES = [
    ("load", "Процедура загрузки"),
    ("unload", "Процедура выгрузки"),
    ("log_control", "Функция лог.контроля"),
]

st.title("Отчёт по процедуре")
st.write(
    "В рамках MVP текст процедуры отправляется во внешний API DeepSeek. "
    "Ключ читается из переменной DEEPSEEK_API_KEY и в форму не вводится."
)

labels = [item[1] for item in TEMPLATES]
picked = st.selectbox("Тип шаблона", labels)
upload = st.file_uploader("Файл .sql", type=["sql"])

if st.button("Построить отчёт"):
    if upload is None:
        st.error("Нужен файл .sql.")
    elif not os.environ.get("DEEPSEEK_API_KEY"):
        st.error(
            "Нет переменной DEEPSEEK_API_KEY. "
            "Без неё отчёт не собрать: текст процедуры уходит во внешний API."
        )
    else:
        template_id = TEMPLATES[labels.index(picked)][0]
        folder = Path(tempfile.mkdtemp())
        sql_path = folder / upload.name
        sql_path.write_bytes(upload.getvalue())
        with st.spinner("Собираю отчёт"):
            result = run(sql_path, template_id, chat=make_deepseek_chat())
        if not result["ok"]:
            st.error(result["message"])
        else:
            st.success("Отчёт собран.")
            data = Path(result["docx_path"]).read_bytes()
            st.download_button(
                "Скачать report.docx",
                data=data,
                file_name="report.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
            report = result["report"]
            remarks = []
            remarks.extend(report.get("schema_remarks") or [])
            remarks.extend(report.get("model_remarks") or [])
            remarks.extend(report.get("close_remarks") or [])
            if remarks:
                st.subheader("Замечания")
                for remark in remarks:
                    st.write(remark.get("text") or "")
