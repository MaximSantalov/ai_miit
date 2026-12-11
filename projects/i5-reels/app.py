"""Локальная студия. Запуск: python app.py"""
import argparse
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import metrics

from agent import DATA, POSTS, PRODUCT, ROOT, generate, markdown, model_enabled

DB = DATA / "studio.sqlite3"
STATUSES = ("На проверке", "Одобрен", "На доработке")
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/dashboard": ("dashboard.html", "text/html"), "/dashboard.js": ("dashboard.js", "text/javascript"),
          "/studio.js": ("studio.js", "text/javascript")}


@contextmanager
def database():
    connection = sqlite3.connect(DB, timeout=15)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def record(tool, result):
    with database() as db:
        db.execute("INSERT INTO log VALUES(?,?,?)", (time.time(), tool, result))


def save(db, script, parent=None, command=""):
    script.update(status=STATUSES[0], parent=parent, command=command)
    return db.execute("INSERT INTO scripts(body) VALUES(?)",
                      (json.dumps(script, ensure_ascii=False),)).lastrowid


def unpack(row):
    if not row:
        raise ValueError("Сценарий не найден.")
    return json.loads(row[1]) | {"id":row[0]}


def get_script(key):
    with database() as db:
        return unpack(db.execute("SELECT id,body FROM scripts WHERE id=?", (key,)).fetchone())


def init():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS scripts(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS log(time REAL, tool TEXT, result TEXT);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, done INTEGER, state TEXT);
        """)
        db.execute("BEGIN IMMEDIATE")
        metrics.prepare(db)
        db.execute("UPDATE model_calls SET status='interrupted' WHERE status='running'")
        db.execute("UPDATE jobs SET state='Прервано перезапуском' WHERE state='В работе'")
        if not db.execute("SELECT 1 FROM scripts LIMIT 1").fetchone():
            for post in POSTS:
                save(db, generate(post, 30, PRODUCT, offline=True))


def state():
    with database() as db:
        db.execute("BEGIN")
        scripts = [unpack(r) for r in db.execute("SELECT id,body FROM scripts ORDER BY id DESC")]
        job = db.execute("SELECT id,done,state FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
    return dict(scripts=scripts, product=PRODUCT, posts=[{k:p[k] for k in ("id","title","text")}
        for p in POSTS], model=model_enabled(), job=dict(zip(("id","done","state"), job)) if job else None)


def clean(value, size):
    if not isinstance(value, str) or len(value) > size:
        raise ValueError(f"Допустимый размер текста — до {size} символов.")
    return value.strip()


def make(data):
    request_id = uuid.uuid4().hex
    try:
        return make_script(data, request_id)
    except ValueError as error:
        with database() as db:
            db.execute("UPDATE model_calls SET status='failed' WHERE request_id=?", (request_id,))
        record("request/error", f"{request_id} {error}")
        raise


def make_script(data, request_id):
    previous = get_script(data["parent"]) if data.get("parent") else None
    command = clean(data.get("command", ""), 1200)
    post_id = data.get("post", previous["source"]["id"] if previous else 1)
    duration = data.get("duration", previous["duration"] if previous else 30)
    picked = re.search(r"пост(?:а|у|ом)?\s*№?\s*(\d+)", command, re.I)
    seconds = re.search(r"(\d+)\s*(?:секунд[а-я]*|сек|с)\b", command, re.I)
    if picked:
        post_id = int(picked[1])
    if seconds:
        duration = int(seconds[1])
    shorter = "короче" in command.lower()
    if shorter and not seconds and type(duration) is int:
        duration = max(20, duration-5)
    if re.search(r"\b(?:опубликуй|смонтируй|озвучь|сгенерируй видео)\b", command, re.I):
        raise ValueError("Студия готовит сценарии. Сформулируйте задачу для сценария.")
    source = clean(data.get("source",""), 6000)
    if source and not picked:
        post = {"id":0, "title":source.splitlines()[0][:80], "text":source}
    elif not post_id and previous:
        post = previous["source"]
    else:
        post = next((p for p in POSTS if p["id"] == post_id), None)
        if not post:
            raise ValueError("Выберите существующий пост из списка.")
    product = data.get("product", previous["product"] if previous else PRODUCT)
    if not isinstance(product,dict):
        raise ValueError("Заполните бриф.")
    product = {k:clean(product.get(k), 1200) for k in PRODUCT}
    if not all(product.values()):
        raise ValueError("Укажите продукт, описание и аудиторию.")
    price = bool(re.search(r"\bцен[а-я]*\b", command, re.I))
    if not model_enabled() and (product != PRODUCT or
        (command and not (price or shorter or picked or seconds))):
        raise ValueError("Для этого брифа или свободной правки подключите модель через прокси курса.")
    focus = "цена" if price else previous.get("focus","") if previous and not picked else ""
    live = model_enabled()
    if type(duration) is not int or not 20 <= duration <= 45:
        raise ValueError("Укажите длительность от 20 до 45 секунд.")
    if live:
        with database() as db:
            db.execute("""INSERT INTO model_calls(request_id,started,model,source,status)
                          VALUES(?,?,?,?,'running')""",
                       (request_id, time.time(), os.environ["OPENAI_MODEL"], post["title"]))
    record("model_draft" if live else "demo_draft", f"{request_id} start")
    def report_usage(usage, elapsed_ms=None):
        with database() as db:
            db.execute("""UPDATE model_calls SET elapsed_ms=?, prompt_tokens=?,
                          completion_tokens=?, total_tokens=? WHERE request_id=?""",
                       (elapsed_ms, usage.get("prompt_tokens"), usage.get("completion_tokens"),
                        usage.get("total_tokens"), request_id))
        record("model/usage", f"{request_id} {json.dumps(usage)}")
    draft = generate(post, duration, product, command, previous, focus=focus, report_usage=report_usage)
    with database() as db:
        key = save(db, draft, previous["id"] if previous else None, command)
        if live:
            db.execute("UPDATE model_calls SET script_id=?,status='saved' WHERE request_id=?", (key,request_id))
    flags = draft["check"]["flags"]
    record("validate/save", f"{request_id} script={key} flags={len(flags)} " + " ".join(flags))
    return {"id":key}


def batch_worker(key, duration, product):
    try:
        for i, post in enumerate(POSTS, 1):
            make(dict(post=post["id"], duration=duration, product=product))
            with database() as db:
                db.execute("UPDATE jobs SET done=? WHERE id=?", (i,key))
        message = "Готово"
    except Exception as error:
        message = str(error) if isinstance(error, ValueError) else "Ошибка фоновой генерации"
    with database() as db:
        db.execute("UPDATE jobs SET state=? WHERE id=?", (message,key))


def action(route, data):
    if route == "/api/create":
        return make(data)
    if route == "/api/batch":
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM jobs WHERE state='В работе'").fetchone():
                raise ValueError("Пакет уже обрабатывается.")
            key = db.execute("INSERT INTO jobs(done,state) VALUES(0,'В работе')").lastrowid
        threading.Thread(target=batch_worker, args=(key,data.get("duration",30),
                         data.get("product",PRODUCT)), daemon=True).start()
        return {"job":key}
    if route == "/api/review":
        status = data.get("status")
        if status not in STATUSES:
            raise ValueError("Неизвестный статус проверки.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            s = unpack(db.execute("SELECT id,body FROM scripts WHERE id=?", (data.get("id"),)).fetchone())
            s["status"] = status
            db.execute("UPDATE scripts SET body=? WHERE id=?", (json.dumps(s),s["id"]))
        record("review", f"{s['id']} {status}")
        return {"id":s["id"]}
    raise ValueError("Неизвестная команда.")


class Handler(BaseHTTPRequestHandler):
    def send(self, body, mime="application/json", status=200, filename=None):
        if not isinstance(body,bytes):
            body = json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in STATIC:
            file, mime = STATIC[path]
            return self.send((ROOT/"web"/file).read_bytes(),mime)
        if path == "/api/state":
            return self.send(state())
        if path == "/api/dashboard":
            request_id = parse_qs(urlsplit(self.path).query).get("request", [None])[0]
            if request_id and not re.fullmatch(r"[a-f0-9]{32}", request_id):
                return self.send({"error":"Неверный номер запроса."},status=400)
            with database() as db:
                report = metrics.snapshot(db, request_id)
            return self.send(report)
        export = re.fullmatch(r"/export/(\d+)\.(md|json)",path)
        if export:
            try:
                s = get_script(int(export[1]))
            except ValueError as error:
                return self.send({"error":str(error)},status=404)
            record("export", f"{export[1]}.{export[2]}")
            body = markdown(s) if export[2]=="md" else json.dumps(s,ensure_ascii=False,indent=2)
            return self.send(body.encode(), "text/markdown" if export[2]=="md" else
                             "application/json", filename=f"reel-{export[1]}.{export[2]}")
        self.send({"error":"Не найдено"}, status=404)

    def do_POST(self):
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Ожидается JSON.")
            length = int(self.headers.get("Content-Length",0))
            if not 0 < length <= 64000:
                raise ValueError("Некорректный размер запроса.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ожидается объект JSON.")
            self.send(action(self.path,data))
        except (ValueError,TypeError,sqlite3.ProgrammingError) as error:
            self.send({"error":str(error)},status=400)


if __name__ == "__main__":
    from course_config import configure_course

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8750)
    parser.add_argument("--logs", action="store_true", help="Показать последние 30 событий")
    args = parser.parse_args()
    if args.logs:
        if DB.is_file():
            with database() as db:
                events = db.execute("SELECT datetime(time,'unixepoch','localtime'),tool,result "
                                    "FROM log ORDER BY rowid DESC LIMIT 30").fetchall()
            for event in reversed(events):
                print(*event, sep=" | ")
        raise SystemExit(0)
    configure_course()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        init()
        print(f"Студия открыта на http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()

