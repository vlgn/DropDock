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

import psutil

ROOT = Path(__file__).resolve().parent
PYTHON = Path(sys.executable)
if os.name == "nt":
    PYTHON = PYTHON.with_name("python.exe")
ENGINE = [PYTHON, "-E", "-s", "-B", ROOT / "engine.py"]
CHILD_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
ACTIVE = {"waiting", "running", "paused", "deferred"}
TYPES = {"all", "images", "videos", "audio"}
ALBUM_PATH = re.compile(r"^/(?:a|albums?|gallery|g)/[^/]+", re.I)


def album_title(url):
    """Best-effort preview while an album waits. Never send the user's cookies."""
    from http.client import HTTPException
    from urllib.request import urlopen

    from bs4 import BeautifulSoup

    try:
        with urlopen(url, timeout=6) as page:
            if page.headers.get_content_type() != "text/html":
                return None
            soup = BeautifulSoup(page.read(131072), "html.parser")
        tag = soup.select_one('meta[property="og:title"][content], meta[name="og:title"][content]')
        heading = soup.select_one("h1")
        text = tag["content"] if tag else heading.get_text(" ") if heading else ""
        return " ".join(text.split())[:300] or None
    except (OSError, ValueError, HTTPException):
        return None


def parse_links(text):
    links = {}
    for index, value in enumerate(text.split(), 1):
        try:
            url = urlsplit(value if "://" in value else "https://" + value)
            host = url.hostname
            if (url.scheme not in ("http", "https") or not host or "." not in host
                    or url.username is not None or any(c in value for c in '<>"\\')
                    or url.port == 0 or not re.fullmatch(rb"[a-z0-9.-]+", host.encode("idna"))):
                raise ValueError
            source = url.geturl()
            if host == "redd.it" and re.fullmatch(r"/[a-zA-Z0-9]+/?", url.path):
                url = url._replace(netloc="www.reddit.com", path="/comments" + url.path.rstrip("/"))
        except ValueError:
            raise ValueError(f"Проверьте ссылку № {index}. Нужен адрес сайта или файла.") from None
        links.setdefault(url.geturl(), source)
    if not links:
        raise ValueError("Сначала вставьте ссылку.")
    return links


class Queue:
    def __init__(self, path, default_folder, dispatch, publish):
        self.path = path
        self.history_path = path.with_name("files.sqlite3")
        self.dispatch = dispatch
        self.publish = publish
        self.process = None
        self.deferred = {}  # Interrupted workers, newest resumes first.
        self.closed = False
        self.state = {"folder": str(default_folder), "cookies": "", "jobs": [], "theme": "dark", "language": "ru"}
        if path.exists():
            self.state.update(json.loads(path.read_text(encoding="utf-8")))
        self.jobs = self.state["jobs"]
        for job in self.jobs:
            if job["status"] in ACTIVE:
                job["status"] = "stopped"
            if not job.get("title") and job.get("directory") and ALBUM_PATH.match(urlsplit(job["url"]).path):
                folder = Path(job["folder"])
                directory = Path(job["directory"])
                if directory != folder and directory.is_relative_to(folder):
                    name = directory.relative_to(folder).parts[0]
                    job["title"] = re.sub(r" \([^()]+\)$", "", name)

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
        new = [dict(id=uuid.uuid4().hex, url=url, source=source, folder=folder, kind=kind, status="waiting")
               for url, source in parse_links(text).items() if (url, kind, folder) not in existing]
        if not new:
            raise ValueError("Эти ссылки уже в очереди.")
        self.jobs.extend(new)
        self.advance()
        albums = [j for j in new if j["status"] == "waiting" and ALBUM_PATH.match(urlsplit(j["url"]).path)]
        if albums:
            threading.Thread(target=self.preview_albums, args=(albums,), daemon=True).start()

    def preview_albums(self, albums):
        for job in albums:
            if self.closed:
                return
            if job["status"] == "waiting" and (title := album_title(job["url"])):
                self.dispatch(self.set_preview, job["id"], title)

    def set_preview(self, key, title):
        job = self.find(key)
        if job and job["status"] == "waiting":
            job["title"] = title
            self.save()

    def find(self, key):
        return next((job for job in self.jobs if job["id"] == key), None)

    def set_paused(self, pause):
        if not self.process or self.process.poll() is not None:
            return False
        try:
            if os.name == "nt":
                worker = psutil.Process(self.process.pid)
                worker.suspend() if pause else worker.resume()
            else:
                os.killpg(self.process.pid, signal.SIGSTOP if pause else signal.SIGCONT)
        except (ProcessLookupError, psutil.NoSuchProcess):
            return False
        except (PermissionError, psutil.AccessDenied):
            raise ValueError("Не удалось приостановить или продолжить загрузку.") from None
        return True

    def action(self, action, key):
        job = self.find(key)
        if action == "clear":
            self.jobs[:] = [j for j in self.jobs if j["status"] in ACTIVE]
        elif not job:
            return
        elif ((action == "pause" and job["status"] == "running")
              or (action == "resume" and job["status"] == "paused")):
            pause = action == "pause"
            if not self.set_paused(pause):
                return
            job.update(status="paused" if pause else "running", speed=0)
            job.pop("message", None)
        elif action == "prioritize" and job["status"] in {"waiting", "deferred"}:
            current = next((j for j in self.jobs if j["status"] in {"running", "paused"}), None)
            if not current or not self.process:
                return
            paused = current["status"] == "paused"
            if not paused and not self.set_paused(True):
                return
            self.deferred[current["id"]] = (self.process, paused)
            current.update(status="deferred", speed=0)
            self.process = None
            self.advance(job)
            return
        elif action == "stop" and job["status"] in ACTIVE:
            if job["status"] in {"running", "paused"}:
                self.terminate(self.process)
            elif job["status"] == "deferred":
                self.terminate(self.deferred.pop(key)[0])
            job["status"] = "stopped"
        elif action == "retry" and job["status"] not in ACTIVE:
            if any(j["status"] in ACTIVE and j["url"] == job["url"] and j["folder"] == job["folder"]
                   and j["kind"] == job["kind"] for j in self.jobs):
                raise ValueError("Эта ссылка уже в очереди.")
            self.jobs.remove(job)
            self.jobs.append({k: job[k] for k in ("id", "url", "source", "folder", "kind", "title") if k in job}
                             | {"status": "waiting"})
        elif action == "remove" and job["status"] not in ACTIVE:
            self.jobs.remove(job)
        self.advance()

    def advance(self, preferred=None):
        if self.closed:
            return
        job = preferred
        if not job and self.deferred:
            job = self.find(next(reversed(self.deferred)))
        if not job:
            job = next((j for j in self.jobs if j["status"] == "waiting"), None)
        if not self.process and job and job["status"] == "deferred":
            self.process, paused = self.deferred.pop(job["id"])
            job["status"] = "paused"
            if preferred or not paused:
                try:
                    if self.set_paused(False):
                        job["status"] = "running"
                except ValueError as exc:
                    job["message"] = str(exc)
        elif not self.process and job:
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
                request = {**job, "cookies": self.state["cookies"], "history": str(self.history_path)}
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
            self.dispatch(self.finished, request["id"], result, process)

    def progress(self, key, event):
        job = self.find(key)
        if not self.closed and job and job["status"] == "running":
            job.update(event)
            self.publish(self.state)

    def finished(self, key, event, process=None):
        if process is self.process:
            self.process = None
        elif key in self.deferred and self.deferred[key][0] is process:
            self.deferred.pop(key)
        else:
            return
        job = self.find(key)
        if job and job["status"] in {"running", "paused", "deferred"}:
            job.update(event)
        self.advance()

    @staticmethod
    def terminate(process):
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   creationflags=CHILD_FLAGS, capture_output=True)
                    if process.poll() is None:
                        process.kill()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                    os.killpg(process.pid, signal.SIGCONT)
            except ProcessLookupError:
                pass

    def close(self):
        self.closed = True
        self.terminate(self.process)
        for process, _ in self.deferred.values():
            self.terminate(process)
        self.deferred.clear()
        for job in self.jobs:
            if job["status"] in ACTIVE:
                job["status"] = "stopped"
        self.save()
