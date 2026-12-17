"""Exercise the actual Qt window with a temporary queue and local HTTP server."""

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dropdock import DropDock, QApplication, QDesktopServices, QFileDialog, Qt, WEB
from PySide6.QtCore import QEvent, QPoint, QTimer
from PySide6.QtTest import QTest


class LocalFiles(BaseHTTPRequestHandler):
    def do_GET(self):
        data = (WEB / "logo.svg").read_bytes()
        if self.path == "/stream.svg":
            data *= 12000
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.path.startswith("/slow"):
            time.sleep(4)
        try:
            if self.path == "/stream.svg":
                for offset in range(0, len(data), 65536):
                    self.wfile.write(data[offset:offset+65536])
                    time.sleep(.055)
                return
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_):
        pass


def wait(check, timeout=16):
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise TimeoutError("Window did not reach expected state")
        QApplication.processEvents()
        time.sleep(.005)


class WindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)
        cls.qt = QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), LocalFiles)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.app = DropDock(self.root / "state.json")
        self.queue = self.app.queue
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.app.deleteLater)
        self.addCleanup(self.queue.close)
        self.queue.state["folder"] = str(self.root / "Моя папка")
        self.app.show()
        self.app.activateWindow()
        self.app.setFocus()
        wait(lambda: self.js('!!window.dock && !!document.documentElement.dataset.theme'))

    def js(self, code):
        values = []
        self.app.page().runJavaScript("JSON.stringify(" + code + ")", 0, values.append)
        wait(lambda: values)
        if values[0]:
            return json.loads(values[0])

    def mouse(self, selector):
        coords = self.js(f'((r)=>[r.x+r.width/2,r.y+r.height/2])(document.querySelector({json.dumps(selector)}).getBoundingClientRect())')
        QTest.mouseClick(self.app.focusProxy(), Qt.LeftButton, pos=QPoint(*map(int, coords)))

    def click(self, selector):
        self.js(f'document.querySelector({json.dumps(selector)}).click()')

    def test_compact_menu(self):
        self.app.resize(670, 510)
        wait(lambda: self.js("innerHeight === 510"))
        self.js(r'dock.paste("example.org/a\nexample.org/b")')
        self.mouse("#kindButton")
        wait(lambda: self.js('!$("#kindMenu").hidden'))
        self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))
        self.assertTrue(self.js('$("#kindMenu").getBoundingClientRect().top >= 0'))
        self.assertTrue(self.js('$("#kindMenu").getBoundingClientRect().bottom <= innerHeight'))
        QTest.keyClick(self.app.focusProxy(), Qt.Key_End)
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Return)
        self.assertEqual(self.js('$("#kind").textContent'), "Только аудио")
        self.assertTrue(self.js('$("#kindMenu").hidden'))

    def test_album_status(self):
        self.app.resize(670, 510)
        job = dict(url="https://bunkr.cr/a/example", id="1", status="running", kind="all",
                   phase="preparing", total=715, count=0, size=0, total_bytes=9*1024**3, percent=0)
        self.js(f'dock.render({json.dumps(dict(self.queue.state, jobs=[job]))})')
        self.assertTrue(self.js('!!$(".info .activity")'))
        self.assertIn("715", self.js('$(".info").innerText'))
        self.assertIn("9 ГБ", self.js('$(".info").innerText'))
        self.assertNotIn("Проверка", self.js('$("article").innerText'))
        self.assertTrue(self.js('!!$(".running [title=Пауза]")'))
        self.assertTrue(self.js('$(".activity").getBoundingClientRect().bottom <= $("progress").getBoundingClientRect().top'))
        self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))

    def test_pause_resume(self):
        self.queue.add(self.base + "/stream.svg", "images")
        wait(lambda: self.queue.jobs[0].get("size", 0) > 0)
        job = self.queue.jobs[0]
        self.assertEqual(job.get("total_bytes"), (WEB / "logo.svg").stat().st_size * 12000)
        self.assertIn("Скачиваю", self.js('$(".activity").innerText'))
        self.mouse(".running [title='Пауза']")
        wait(lambda: job["status"] == "paused")
        partial = next(self.root.rglob("*.part"))
        size = partial.stat().st_size
        self.assertGreater(size, 0)
        QTest.qWait(900)
        self.assertEqual(partial.stat().st_size, size)
        self.assertIn("На паузе", self.js('$(".activity").innerText'))
        self.assertNotIn("/с", self.js('$(".meta").innerText'))
        self.mouse(".paused [title='Продолжить']")
        wait(lambda: job["status"] == "done")
        self.assertEqual(next(self.root.rglob("stream.svg")).read_bytes(), (WEB / "logo.svg").read_bytes()*12000)

    def test_open_source(self):
        url = "https://redd.it/xyz?src=original#post"
        with patch.object(self.queue, "advance"):
            self.queue.add(url, "all")
        job = self.queue.jobs[0]
        with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
            for status in ("waiting", "running", "paused", "done", "error"):
                job["status"] = status
                self.queue.save()
                wait(lambda: self.js(f'!!$(".{status} .source")'))
                self.mouse(".source")
                wait(lambda: launch.called)
                self.assertEqual(launch.call_args.args[0].toString(), url)
                launch.reset_mock()
            job["source"] = "file:///etc/hosts"
            self.click(".source")
            wait(lambda: self.js('!$("#toast").hidden'))
            launch.assert_not_called()

    def test_pending_album_title(self):
        with patch("downloads.album_title", return_value="День у моря"):
            self.queue.add(self.base + "/slow.svg " + self.base + "/a/yz83", "all")
            wait(lambda: self.js('$(".waiting .name")?.textContent') == "День у моря")
        self.assertEqual(self.queue.jobs[1]["status"], "waiting")
        self.assertEqual(self.queue.jobs[1]["url"], self.base + "/a/yz83")

    def test_stop_paused(self):
        self.queue.add(self.base + "/slow.svg\n" + self.base + "/next.svg", "all")
        job = self.queue.jobs[0]
        self.queue.action("pause", job["id"])
        self.assertEqual(job["status"], "paused")
        self.queue.action("clear", None)
        self.assertEqual(len(self.queue.jobs), 2)
        self.queue.action("stop", job["id"])
        wait(lambda: self.queue.jobs[-1]["status"] == "done")
        self.assertEqual(job["status"], "stopped")

    def test_interactions(self):
        self.assertTrue(self.js('!!window.dock'))
        self.assertTrue(self.js('!!$("#kindMenu") && !$(".options select")'))
        self.assertEqual(self.js('document.documentElement.dataset.theme'), "dark")
        self.click("#theme")
        wait(lambda: self.js('document.documentElement.dataset.theme') == "light")
        self.assertEqual(json.loads(self.queue.path.read_text(encoding="utf-8"))["theme"], "light")
        self.mouse("#kindButton")
        self.mouse('[data-kind="videos"]')
        self.assertEqual(self.js('$("#kind").textContent'), "Только видео")
        self.click("#theme")
        wait(lambda: self.js('document.documentElement.dataset.theme') == "dark")
        self.assertEqual(self.js('$("#kind").textContent'), "Только видео")
        self.mouse("#kindButton")
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Down)
        self.assertEqual(self.js('document.activeElement.dataset.kind'), "images")
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Escape)
        self.assertTrue(self.js('$("#kindMenu").hidden'))
        self.assertEqual(self.js('$("#kind").textContent'), "Только видео")
        self.mouse("#kindButton")
        self.click('[data-kind="images"]')
        destination = self.root / "Отдельная папка"
        destination.mkdir()

        def choose_folder():
            dialog = self.qt.activeModalWidget()
            if not isinstance(dialog, QFileDialog):
                QTimer.singleShot(50, choose_folder)
                return
            dialog.setDirectory(str(destination))
            QTimer.singleShot(150, dialog.accept)

        QTimer.singleShot(100, choose_folder)
        self.click("#folder")
        wait(lambda: self.queue.state["folder"] == str(destination))
        self.click("#catalog")
        self.js('($("input").value = "redgif", searchSites())')
        wait(lambda: self.js('$("#matches").textContent.includes("redgifs.com")'))
        self.click("#sites .close")
        self.click("#preferences")
        self.assertTrue(self.js('$("#settings").open'))
        self.click("#settings .close")
        self.js('dock.paste("file:///bad")')
        self.click("form .primary")
        wait(lambda: self.js('!$("#toast").hidden'))
        self.assertEqual(self.queue.jobs, [])

        links = [self.base + "/slow.svg", self.base + "/sample.svg", self.base + "/unsupported"]
        self.qt.clipboard().setText("\n".join(links))
        self.click("#reset")
        self.click("#paste")
        wait(lambda: self.js("input.value") == "\n".join(links))
        self.click("form .primary")
        wait(lambda: self.js('$$("article").length === 3'))
        self.assertEqual({j["kind"] for j in self.queue.jobs}, {"images"})
        self.click(".running [title='Остановить']")
        wait(lambda: [job["status"] for job in self.queue.jobs] == ["stopped", "done", "error"])
        self.assertEqual((destination / "sample.svg").read_bytes(), (WEB / "logo.svg").read_bytes())
        self.click("nav [data-filter='done']")
        self.assertEqual(self.js('$$("article").length'), 1)
        with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
            self.click("article [title='Открыть папку загрузки']")
            wait(lambda: launch.called)
            self.assertEqual(Path(launch.call_args.args[0].toLocalFile()), destination)
        self.click("nav [data-filter='all']")
        self.click(".stopped [title='Повторить']")
        wait(lambda: self.js('$$(".done").length === 2'))
        self.click("#clear")
        self.click("#clearAll")
        wait(lambda: self.queue.jobs == [])
        self.assertEqual(len(list(self.root.rglob("*.svg"))), 2)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
