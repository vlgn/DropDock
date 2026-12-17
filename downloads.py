"""Desktop queue. Only the UI thread changes its state."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PYTHON = Path(sys.executable)
if os.name == "nt":
    PYTHON = PYTHON.with_name("python.exe")
ENGINE = [PYTHON, "-E", "-s", "-B", ROOT / "engine.py"]
CHILD_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
ACTIVE = {"waiting", "running"}
TYPES = {"all", "images", "videos", "audio"}


def parse_urls(text):
    links = []
    for value in text.split():
        try:
            url = urlsplit(value if "://" in value else "https://" + value)
            host = url.hostname
            if (url.scheme not in ("http", "https") or not host or "." not in host
                    or url.username is not None or any(c in value for c in '<>"\\')
                    or url.port == 0 or not re.fullmatch(rb"[a-z0-9.-]+", host.encode("idna"))):
                raise ValueError
            if host == "redd.it" and re.fullmatch(r"/[a-zA-Z0-9]+/?", url.path):
                url = url._replace(netloc="www.reddit.com", path="/comments" + url.path.rstrip("/"))
        except ValueError:
            raise ValueError(f"Проверьте ссылку № {len(links) + 1}. Нужен адрес сайта или файла.") from None
        links.append(url.geturl())
    if not links:
        raise ValueError("Сначала вставьте ссылку.")
    return list(dict.fromkeys(links))


class Queue:
    def __init__(self, path, default_folder, dispatch, publish):
        self.path = path
        self.dispatch = dispatch
        self.publish = publish
        self.process = None
        self.closed = False
        self.state = {"folder": str(default_folder), "cookies": "", "jobs": [], "theme": "dark"}
        if path.exists():
            self.state.update(json.loads(path.read_text(encoding="utf-8")))
        self.jobs = self.state["jobs"]
        for job in self.jobs:
            if job["status"] in ACTIVE:
                job["status"] = "stopped"

    def save(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.path)
        self.publish(self.state)

    def add(self, text, kind):
        if kind not in TYPES:
            raise ValueError("Выберите тип файлов.")
        existing = {(j["url"], j["kind"], j["folder"]) for j in self.jobs if j["status"] in ACTIVE}
        folder = self.state["folder"]
        new = [dict(id=uuid.uuid4().hex, url=url, folder=folder, kind=kind, status="waiting")
               for url in parse_urls(text) if (url, kind, folder) not in existing]
        if not new:
            raise ValueError("Эти ссылки уже в очереди.")
        self.jobs.extend(new)
        self.advance()

    def find(self, key):
        return next((job for job in self.jobs if job["id"] == key), None)

    def action(self, action, key):
        job = self.find(key)
        if action == "clear":
            self.jobs[:] = [j for j in self.jobs if j["status"] in ACTIVE]
        elif not job:
            return
        elif action == "stop" and job["status"] in ACTIVE:
            if job["status"] == "running":
                self.terminate()
            job["status"] = "stopped"
        elif action == "retry" and job["status"] not in ACTIVE:
            if any(j["status"] in ACTIVE and j["url"] == job["url"] and j["folder"] == job["folder"]
                   and j["kind"] == job["kind"] for j in self.jobs):
                raise ValueError("Эта ссылка уже в очереди.")
            self.jobs.remove(job)
            self.jobs.append({k: job[k] for k in ("id", "url", "folder", "kind")} | {"status": "waiting"})
        elif action == "remove" and job["status"] not in ACTIVE:
            self.jobs.remove(job)
        self.advance()

    def advance(self):
        if self.closed:
            return
        job = next((j for j in self.jobs if j["status"] == "waiting"), None)
        if not self.process and job:
            job["status"] = "running"
            work = tempfile.TemporaryDirectory(prefix="dropdock-")
            try:
                self.process = subprocess.Popen(
                    ENGINE, cwd=work.name, start_new_session=os.name != "nt", creationflags=CHILD_FLAGS,
                    env={**os.environ, "CDL_APPDATA_FOLDER": work.name},
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
                )
            except OSError:
                work.cleanup()
                job.update(status="error", message="Не удалось запустить Cyberdrop-DL.")
                self.dispatch(self.advance)
            else:
                request = {**job, "cookies": self.state["cookies"]}
                threading.Thread(target=self.read, args=(self.process, request, work)).start()
        self.save()

    def read(self, process, request, work):
        result = None
        with work, process:
            try:
                with process.stdin:
                    json.dump(request, process.stdin)
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if "status" in event:
                        result = event
                    else:
                        self.dispatch(self.progress, request["id"], event)
            except BrokenPipeError:
                pass
        if not result or process.returncode:
            result = dict(status="error", message="Загрузка прервалась. Проверьте ссылку и повторите.")
        if not self.closed:
            self.dispatch(self.finished, request["id"], result)

    def progress(self, key, event):
        job = self.find(key)
        if not self.closed and job and job["status"] == "running":
            job.update(event)
            self.publish(self.state)

    def finished(self, key, event):
        self.process = None
        job = self.find(key)
        if job and job["status"] == "running":
            job.update(event)
        self.advance()

    def terminate(self):
        if self.process and self.process.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                                   creationflags=CHILD_FLAGS, capture_output=True)
                    if self.process.poll() is None:
                        self.process.kill()
                else:
                    os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def close(self):
        self.closed = True
        self.terminate()
        for job in self.jobs:
            if job["status"] in ACTIVE:
                job["status"] = "stopped"
        self.save()
