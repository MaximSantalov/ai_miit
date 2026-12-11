"""Хранилище телеметрии вызовов модели и выборки для дашборда."""
import json
import re
import sqlite3


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS model_calls(
        request_id TEXT PRIMARY KEY, started REAL, model TEXT, source TEXT,
        status TEXT NOT NULL, elapsed_ms INTEGER, prompt_tokens INTEGER,
        completion_tokens INTEGER, total_tokens INTEGER, script_id INTEGER UNIQUE)""")
    # Older scripts only contain the measurements actually returned at that time.
    db.execute("""INSERT OR IGNORE INTO model_calls
        (request_id, model, source, status, prompt_tokens, completion_tokens, total_tokens, script_id)
        SELECT 'archive-' || id, json_extract(body,'$.model'), json_extract(body,'$.source.title'),
            'saved', json_extract(body,'$.usage.prompt_tokens'), json_extract(body,'$.usage.completion_tokens'),
            json_extract(body,'$.usage.total_tokens'), id FROM scripts
        WHERE json_extract(body,'$.mode') = 'Модель'
        AND NOT EXISTS (SELECT 1 FROM model_calls WHERE script_id=scripts.id)""")
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        restore_logged_requests(db)
        db.execute("PRAGMA user_version=1")


def restore_logged_requests(db):
    """Reconnect pre-dashboard log events using their original correlation IDs."""
    earlier = {}
    for stamp, tool, message in db.execute("SELECT time,tool,result FROM log ORDER BY rowid"):
        key, _, detail = message.partition(" ")
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            continue
        if tool == "model_draft":
            earlier[key] = {"start": stamp, "status": "interrupted", "usage": {}}
        call = earlier.get(key)
        if call is None:
            continue
        if tool == "model/usage":
            call["usage"] = json.loads(detail)
        elif tool == "request/error":
            call["status"] = "failed"
        elif tool == "validate/save":
            match = re.match(r"script=(\d+)\b", detail)
            if match:
                db.execute("UPDATE model_calls SET request_id=?,started=? WHERE request_id=?",
                           (key, call["start"], "archive-" + match[1]))
                call["status"] = "saved"
    for key, call in earlier.items():
        if call["status"] != "saved":
            usage = call["usage"]
            db.execute("""INSERT OR IGNORE INTO model_calls
                (request_id,started,status,prompt_tokens,completion_tokens,total_tokens)
                VALUES(?,?,?,?,?,?)""", (key, call["start"], call["status"], usage.get("prompt_tokens"),
                                          usage.get("completion_tokens"), usage.get("total_tokens")))


def snapshot(db, request_id=None):
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    summary = db.execute("""SELECT count(*) AS calls, count(total_tokens) AS metered,
        sum(total_tokens) AS tokens, avg(elapsed_ms) AS avg_ms, sum(elapsed_ms) AS elapsed_ms,
        count(CASE WHEN status IN ('failed','interrupted') THEN 1 END) AS errors
        FROM model_calls""").fetchone()
    calls = db.execute("SELECT * FROM model_calls ORDER BY started DESC, script_id DESC LIMIT 100")
    condition = "WHERE result LIKE ?" if request_id else ""
    params = (request_id + " %",) if request_id else ()
    logs = db.execute(f"SELECT time,tool,result FROM log {condition} ORDER BY rowid DESC LIMIT 150", params)
    return {"summary": dict(summary), "calls": [dict(row) for row in calls],
            "logs": [dict(row) for row in logs]}
