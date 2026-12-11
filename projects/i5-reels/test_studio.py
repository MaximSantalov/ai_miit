import json
import io
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import urlopen

import pytest

import app
import agent
from agent import POSTS, PRODUCT, demo, generate, validate


@pytest.fixture(autouse=True)
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DB", tmp_path / "test.sqlite3")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    app.init()


@pytest.mark.parametrize("duration", [20, 30, 45])
def test_original_library_scripts(duration):
    for post in POSTS:
        s = generate(post, duration, PRODUCT)
        assert not s["check"]["flags"], (post["title"], s["check"])
        assert s["scenes"][0]["start"] == 0 and s["scenes"][-1]["end"] == duration
        assert s["voiceover"] == " ".join(scene["voice"] for scene in s["scenes"])


def test_risk_flags():
    s = generate(POSTS[0], 30, PRODUCT)
    s["scenes"][1].update(start=0, end=1, voice=POSTS[0]["text"] + " Гарантируем!")
    flags = " ".join(validate(s, [POSTS[0]["text"]])["flags"])
    assert all(term in flags for term in ["Совпадение", "границы", "речь", "обещание"])


def test_dialog_versions_and_persistence():
    new = app.make({"command":"сделай ролик из поста 7 на 35 секунд"})["id"]
    revised = app.make({"parent":new, "command":"короче, сделай акцент на цене"})["id"]
    app.action("/api/review", {"id":revised, "status":"Одобрен"})
    app.init()
    result = app.get_script(revised)
    assert (result["source"]["id"], result["duration"], result["parent"]) == (7,30,new)
    assert "Цена за грамм" in result["scenes"][1]["screen"]
    assert result["status"] == "Одобрен" and app.get_script(new)["status"] == "На проверке"
    assert len(app.state()["scripts"]) == 12


@pytest.mark.parametrize("payload", [{"duration":19}, {"duration":46}, {"source":"Моя тема"},
    {"command":"опубликуй ролик"}, {"command":"из поста 99"}, {"command":"измени тон"}])
def test_clarification_preserves_library(payload):
    with pytest.raises(ValueError):
        app.make(payload)
    assert len(app.state()["scripts"]) == 10
    with app.database() as db:
        failure = db.execute("SELECT result FROM log WHERE tool='request/error'").fetchone()
    assert failure and failure[0].split(" ", 1)[1]


def test_background_batch():
    app.action("/api/batch", {"duration":25})
    for _ in range(120):
        state = app.state()
        if state["job"]["state"] != "В работе":
            break
        time.sleep(.025)
    assert state["job"]["done"] == 10 and state["job"]["state"] == "Готово"
    assert len(state["scripts"]) == 20


def test_invalid_model_reply_retains_usage(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost/v1")
    monkeypatch.setenv("OPENAI_MODEL", "test")
    reply = {"choices": [{"message": {"content": "не JSON"}}], "usage": {"total_tokens": 23}}
    monkeypatch.setattr(agent.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(reply).encode()))
    with pytest.raises(ValueError, match="JSON"):
        app.make({"post": 7})
    assert len(app.state()["scripts"]) == 10
    with app.database() as db:
        rows = db.execute("SELECT tool,result FROM log ORDER BY rowid").fetchall()
    assert [r[0] for r in rows] == ["model_draft", "model/usage", "request/error"]
    assert len({r[1].split()[0] for r in rows}) == 1
    assert json.loads(rows[1][1].split(" ", 1)[1]) == {"total_tokens": 23}
    with app.database() as db:
        report = app.metrics.snapshot(db)
    assert report["summary"]["errors"] == 1 and report["summary"]["tokens"] == 23
    assert report["calls"][0]["elapsed_ms"] >= 0


def test_long_revision_history_has_bounded_context(monkeypatch):
    contexts = []
    def fake_model(context, report_usage):
        contexts.append(context)
        raw = demo(POSTS[0], context["duration"], "")
        raw["scenes"][1]["screen"] = context["revision"]
        report_usage({})
        return raw, {}
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost/v1")
    monkeypatch.setenv("OPENAI_MODEL", "test")
    monkeypatch.setattr(agent, "model_draft", fake_model)
    parent = 1
    for i in range(20):
        parent = app.make({"parent": parent, "command": f"Версия [{i}]"})["id"]
    assert len(contexts) == 20
    last = contexts[-1]
    assert len(last["previous"]) == 4 and last["previous"][1]["screen"] == "Версия [18]"
    assert last["revision"] == "Версия [19]"
    assert "Версия [0]" not in json.dumps(last, ensure_ascii=False)
    assert len(app.state()["scripts"]) == 30


@pytest.mark.parametrize("usage", [{"prompt_tokens":81,"completion_tokens":37,"total_tokens":118}, {}])
def test_proxy_and_exports(monkeypatch, usage):
    seen = []
    class Proxy(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            answer = json.dumps(demo(POSTS[0],30,""), ensure_ascii=False)
            reply = {"choices":[{"message":{"content":answer}}]}
            if usage:
                reply["usage"] = usage
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())
    with HTTPServer(("127.0.0.1",0), Proxy) as proxy:
        thread = threading.Thread(target=proxy.handle_request)
        thread.start()
        monkeypatch.setenv("OPENAI_BASE_URL",f"http://127.0.0.1:{proxy.server_port}/v1")
        monkeypatch.setenv("OPENAI_MODEL","course-test")
        key = app.make({"source":"Своя тема", "duration":30})["id"]
        thread.join(2)
    assert seen[0]["model"] == "course-test"
    assert app.get_script(key)["mode"] == "Модель"
    assert app.get_script(key)["usage"] == usage
    with app.database() as db:
        request_id, stats = db.execute("SELECT result FROM log WHERE tool='model/usage'").fetchone()[0].split(" ", 1)
        assert json.loads(stats) == usage
        assert request_id in db.execute("SELECT result FROM log WHERE tool='validate/save'").fetchone()[0]
    assert "Своя тема" in seen[0]["messages"][1]["content"]
    with HTTPServer(("127.0.0.1",0), app.Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            report = json.load(urlopen(f"{base}/api/dashboard?request={request_id}"))
            assert report["summary"]["calls"] == 1
            assert report["summary"]["tokens"] == usage.get("total_tokens")
            assert report["calls"][0]["script_id"] == key and report["calls"][0]["status"] == "saved"
            assert report["calls"][0]["elapsed_ms"] >= 0
            assert all(e["result"].startswith(request_id) for e in report["logs"])
            assert b'dashboard.js' in urlopen(f"{base}/dashboard").read()
            assert json.load(urlopen(f"{base}/export/{key}.json"))["id"] == key
            md = urlopen(f"{base}/export/{key}.md").read().decode()
            assert all(s in md for s in ["Исходный пост","Зацепка","Видеоряд","Призыв","Полный текст озвучки","Проверка"])
        finally:
            server.shutdown()
            thread.join()


def test_stats_migration_and_demo_exclusion():
    app.make({"post":7})
    old = generate(POSTS[0], 30, PRODUCT)
    old.update(mode="Модель", usage={"total_tokens":47})
    req = "1" * 32
    with app.database() as db:
        key = app.save(db, old)
        db.execute("PRAGMA user_version=0")
    app.record("model_draft", req + " start")
    app.record("validate/save", req + f" script={key} flags=0")
    app.init()
    app.init()
    with app.database() as db:
        report = app.metrics.snapshot(db)
    assert report["summary"]["calls"] == 1 and report["summary"]["tokens"] == 47
    assert report["calls"][0]["elapsed_ms"] is None
    assert report["calls"][0]["request_id"] == req

