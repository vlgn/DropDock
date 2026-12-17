"""Exercise the actual Qt window with a temporary queue and local HTTP server."""

import json
import subprocess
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
from PySide6.QtCore import QEvent, QLocale, QPoint, QTimer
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
        QLocale.setDefault(QLocale("ru_RU"))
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

    def pick_directory(self, button, destination):
        def choose_folder():
            dialog = self.qt.activeModalWidget()
            if not isinstance(dialog, QFileDialog):
                QTimer.singleShot(50, choose_folder)
                return
            dialog.setDirectory(str(destination))
            QTimer.singleShot(150, dialog.accept)

        QTimer.singleShot(100, choose_folder)
        self.click(button)

    def test_language_on_startup(self):
        QLocale.setDefault(QLocale("en_US"))
        self.addCleanup(QLocale.setDefault, QLocale("ru_RU"))
        path = self.root / "other.json"
        for saved, expected in [(None, "en"), ({}, "ru"), ({"language": "en"}, "en")]:
            if saved is not None:
                path.write_text(json.dumps(saved), encoding="utf-8")
            window = DropDock(path)
            self.assertEqual(window.queue.state["language"], expected)
            window.close()

    def test_language(self):
        self.app.resize(670, 510)
        self.click("#preferences")
        self.assertTrue(self.js('!!$("[data-language=en]")'))
        self.mouse("[data-language=en]")
        wait(lambda: self.js('document.documentElement.lang === "en"'))
        self.assertEqual(self.js('staticText.filter(([node, text]) => !Object.hasOwn(english, text)).length'), 0)
        self.assertEqual(self.js('t("Сайт вернул ошибку 500.")'), "The site returned error 500.")
        self.assertEqual(self.js('$("#settings h2").textContent'), "Settings")
        self.assertEqual(self.js('$("#preferences").title'), "Settings")
        self.assertEqual(self.js('$("#kind").textContent'), "All files")
        self.assertEqual(self.js('$("#kindMenu [data-kind=videos]").textContent'), "Videos only")
        self.assertEqual(self.js('$("#empty h2").textContent'), "Queue is empty")
        self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))
        self.assertEqual(json.loads(self.queue.path.read_text(encoding="utf-8"))["language"], "en")
        self.app.message(dict(action="language", language="unknown"))
        self.assertEqual(self.queue.state["language"], "en")
        self.click("#settings .close")
        self.js('dock.paste("file:///bad")')
        self.click("form .primary")
        wait(lambda: self.js('$("#toast").textContent.includes("link 1")'))
        folder = self.root / "Фотоальбом"
        folder.mkdir()
        (folder / "Озеро.jpg").touch()
        self.click("#sortFiles")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)) as choose:
            self.click("#sortFolder")
            wait(lambda: self.js('$("#sorter").dataset.stage === "preview"'))
            self.assertEqual(choose.call_args.args[1], "Choose a folder to sort")
        self.assertIn("Photos", self.js('$("#sortGroups").textContent'))
        self.assertEqual(self.js('$("#sortApply").textContent'), "Move files")
        self.click("#sortApply")
        wait(lambda: self.js('$("#sorter").dataset.stage === "done"'))
        self.assertTrue((folder / "Photos/Озеро.jpg").is_file())
        self.click("#sortCancel")
        job = dict(url=self.base + "/test.mp4", id="1", status="running", kind="videos",
                   phase="receiving", title="Снять", count=1, total=3, size=1536, total_bytes=3072)
        self.queue.jobs.append(job)
        self.queue.save()
        wait(lambda: self.js('!!$(".running [title=Pause]")'))
        self.assertIn("1.5 KB of 3 KB", self.js('$(".meta").textContent'))
        self.assertIn("Downloading", self.js('$(".activity").textContent'))
        self.assertEqual(self.js('$(".name").textContent'), "Снять")
        self.assertFalse(self.app.close())
        wait(lambda: self.js('$("#exitConfirm").open'))
        self.assertEqual(self.js('$("#stay").textContent'), "Stay")
        self.click("#stay")
        self.click("#preferences")
        self.click("[data-language=ru]")
        wait(lambda: self.js('document.documentElement.lang === "ru"'))
        self.assertTrue(self.js('!!$(".running [title=Пауза]")'))
        self.assertEqual(self.js('$("#settings h2").textContent'), "Настройки")
        self.assertEqual(self.js('$("#stay").textContent'), "Остаться")
        self.assertEqual(self.js('$("#kind").textContent'), "Все файлы")

    def test_sort_files(self):
        folder = self.root / "Отпуск"
        nested = folder / "День 1"
        nested.mkdir(parents=True)
        (nested / "парк.jpg").write_bytes(b"photo")
        (folder / "парк.jpg").write_bytes(b"second")
        (folder / "заметки.txt").write_bytes(b"text")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:r=1:d=45",
                        "-c:v", "mpeg4", str(nested / "море.mp4")], check=True)
        self.app.resize(670, 510)
        wait(lambda: self.js("innerHeight === 510"))
        self.mouse("#sortFiles")
        wait(lambda: self.js('$("#sorter").open'))
        self.assertTrue(self.js('$("#sortApply").disabled'))
        self.assertFalse(self.js("splitVideos()"))
        self.pick_directory("#sortFolder", folder)
        wait(lambda: self.js('$("#sorter").dataset.stage === "preview"'))
        self.assertEqual(self.js('[...$$("#sortGroups strong")].map(e => e.textContent)'), ["2", "1"])
        self.mouse("#sortDuration")
        wait(lambda: self.js('$("#sortGroups").textContent.includes("Свыше 15 до 45 с")'))
        self.assertTrue(self.js('$("#sortApply").getBoundingClientRect().bottom <= innerHeight'))
        self.assertFalse((folder / "Фото").exists())
        self.assertTrue((nested / "море.mp4").exists())
        self.mouse("#sortApply")
        wait(lambda: self.js('$("#sorter").dataset.stage === "done"'))
        self.assertIn("3", self.js('$("#sortStatus").textContent'))
        self.assertIn("1", self.js('$("#sortNote").textContent'))
        self.assertTrue((folder / "Видео/Свыше 15 до 45 с/море.mp4").is_file())
        self.assertEqual({p.read_bytes() for p in (folder / "Фото").iterdir()}, {b"photo", b"second"})
        self.assertTrue((folder / "заметки.txt").exists())
        self.assertEqual(self.queue.state["folder"], str(self.root / "Моя папка"))
        with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
            self.mouse("#sortApply")
            wait(lambda: launch.called)
            self.assertEqual(Path(launch.call_args.args[0].toLocalFile()), folder)
        self.mouse("#sortCancel")
        wait(lambda: self.app.sort_plan is None)

    def test_repeat_after_sort(self):
        url = self.base + "/sample.svg"
        folder = Path(self.queue.state["folder"])
        self.queue.add(url, "images")
        wait(lambda: self.queue.jobs[0]["status"] == "done")
        self.assertTrue(self.queue.history_path.exists())
        self.click("#sortFiles")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
            self.click("#sortFolder")
            wait(lambda: self.js('$("#sorter").dataset.stage === "preview"'))
        self.click("#sortApply")
        wait(lambda: self.js('$("#sorter").dataset.stage === "done"'))
        self.click("#sortCancel")
        self.queue.action("clear", None)
        self.queue.add(url, "all")
        wait(lambda: self.js('!!$(".existing")'))
        self.assertEqual(self.js('$(".existing .pill").textContent'), "Уже на диске")
        self.assertEqual(list(folder.rglob("*.svg")), [folder / "Фото/sample.svg"])
        self.assertEqual(Path(self.queue.jobs[0]["directory"]), folder / "Фото")

    def test_sort_cancel(self):
        folder = self.root / "Архив"
        folder.mkdir()
        source = folder / "видео.mp4"
        source.touch()
        self.click("#theme")
        self.click("#sortFiles")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
            self.click("#sortFolder")
            wait(lambda: self.js('$("#sorter").dataset.stage === "preview"'))
        self.click("#sortCancel")
        wait(lambda: self.app.sort_plan is None)
        self.app.sort_action("sort_move", False)
        self.assertTrue(source.exists())
        self.click("#sortFiles")
        self.click("#sortDuration")
        hold = threading.Event()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)), \
                patch("sorter.probe", side_effect=lambda path: hold.wait(5)):
            self.click("#sortFolder")
            wait(lambda: self.js('$("#sorter").dataset.stage === "scan"'))
            self.assertTrue(self.js('$("#sortApply").hidden && $("#sortFolder").disabled'))
            self.click("#sortCancel")
            wait(lambda: self.app.sort_plan.cancel.is_set())
            hold.set()
            wait(lambda: self.js('$("#sorter").dataset.stage === "cancelled"'))
        self.app.sort_action("sort_move", True)
        self.assertEqual(list(folder.iterdir()), [source])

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

    def test_exit_confirmation(self):
        self.app.resize(670, 510)
        self.app.setAttribute(Qt.WA_DeleteOnClose, False)
        self.queue.add(self.base + "/stream.svg\n" + self.base + "/next.svg", "images")
        wait(lambda: self.queue.jobs[0].get("size", 0) > 0)
        process = self.queue.process
        self.assertTrue(self.js('!!$("#exitConfirm")'))
        self.assertFalse(self.app.close())
        wait(lambda: self.js('$("#exitConfirm").open'))
        self.assertEqual(self.js("document.activeElement.id"), "stay")
        self.assertTrue(self.js('["#exitConfirm", "#exitConfirm h2", "#exitConfirm p"].every(s => $(s).scrollWidth <= $(s).clientWidth && $(s).scrollHeight <= $(s).clientHeight)'))
        self.mouse("#stay")
        wait(lambda: self.js('!$("#exitConfirm").open'))
        self.assertIs(self.queue.process, process)
        self.assertIsNone(process.poll())
        self.assertEqual(self.queue.jobs[0]["status"], "running")
        self.queue.action("pause", self.queue.jobs[0]["id"])
        self.click("#theme")
        wait(lambda: self.js('document.documentElement.dataset.theme === "light"'))
        self.assertFalse(self.app.close())
        wait(lambda: self.js('$("#exitConfirm").open'))
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Escape)
        wait(lambda: self.js('!$("#exitConfirm").open'))
        self.assertEqual(self.queue.jobs[0]["status"], "paused")
        self.assertFalse(self.app.close())
        wait(lambda: self.js('$("#exitConfirm").open'))
        self.mouse("#leave")
        wait(lambda: self.queue.closed and not self.app.isVisible())
        wait(lambda: process.poll() is not None)
        saved = json.loads(self.queue.path.read_text(encoding="utf-8"))
        self.assertEqual([job["status"] for job in saved["jobs"]], ["stopped", "stopped"])

    def test_exit_empty_queue(self):
        self.app.setAttribute(Qt.WA_DeleteOnClose, False)
        self.assertTrue(self.app.close())
        self.assertTrue(self.queue.closed)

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
        wait(lambda: self.js('!$("#kindMenu").hidden'))
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Down)
        wait(lambda: self.js('document.activeElement.dataset.kind') == "images")
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Escape)
        wait(lambda: self.js('$("#kindMenu").hidden'))
        self.assertEqual(self.js('$("#kind").textContent'), "Только видео")
        self.mouse("#kindButton")
        self.click('[data-kind="images"]')
        destination = self.root / "Отдельная папка"
        destination.mkdir()

        self.pick_directory("#folder", destination)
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
