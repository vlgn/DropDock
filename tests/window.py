"""Exercise the actual Qt window with a temporary queue and local HTTP server."""

import json
import os
import shutil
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
from duplicates import FFMPEG
from PySide6.QtCore import QEvent, QLocale, QPoint, QTimer
from PySide6.QtTest import QTest


class LocalFiles(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/missing.svg" and not getattr(self.server, "restored", False):
            self.send_error(404)
            return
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

    @unittest.skipUnless(sys.platform.startswith("linux") and (WEB.parent / ".venv/bin/python").is_file(),
                         "Requires the Linux installation layout")
    def test_legacy_linux_shortcut(self):
        # Older GNOME shortcuts run the script with the system interpreter.
        launcher = [sys._base_executable, "-S", str(WEB.parent / "dropdock.py")]
        env = dict(os.environ, TMPDIR=str(self.root), XDG_STATE_HOME=str(self.root))
        socket = self.root / f"dropdock-{os.getuid()}"
        with subprocess.Popen(launcher, env=env, cwd=self.root, stderr=subprocess.PIPE, text=True) as app:
            try:
                wait(lambda: socket.exists() or app.poll() is not None)
                if app.poll() is not None:
                    self.fail(app.stderr.read())
                again = subprocess.run(launcher, env=env, cwd=self.root, capture_output=True, timeout=15)
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertIsNone(app.poll())
            finally:
                if app.poll() is None:
                    app.terminate()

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

    def test_duplicates(self):
        from PySide6.QtGui import QImage

        self.app.resize(670, 510)
        folder = self.root / "Отпуск"
        nested = folder / "Вторая папка"
        nested.mkdir(parents=True)
        image = QImage(120, 80, QImage.Format_RGB32)
        image.fill(Qt.blue)
        for path in [folder / "исходник.png", nested / "копия.png"]:
            image.setText("Description", path.name)
            self.assertTrue(image.save(str(path)))
        wait(lambda: self.js("innerWidth <= 670"))
        self.mouse("#findDuplicates")
        wait(lambda: self.js('$("#duplicates").open'))
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
            self.click("#duplicateFolder")
            wait(lambda: self.js('$("#duplicateFolder span").textContent') == str(folder))
        self.mouse("#duplicateStart")
        wait(lambda: self.js('$$(".duplicate-file").length === 2'))
        self.assertIn("Вторая папка", self.js('$("#duplicateResults").innerText'))
        self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))
        wait(lambda: self.js('[...$$(".duplicate-row img")].every(i => i.naturalWidth === 120)'))
        self.assertTrue(self.js('$$(".duplicate-row")[0].offsetTop === $$(".duplicate-row")[1].offsetTop'))
        self.mouse(".duplicate-row .preview")
        wait(lambda: self.js('$("#duplicateViewer").open && $("#duplicateViewer img").naturalWidth === 120'))
        self.assertTrue(self.js('$("#videoControls").hidden && $("#videoSurface").hidden'))
        self.assertIsNone(self.app.player)
        self.assertIn("исходник", self.js('$("#viewerName").textContent'))
        self.assertEqual(self.js('$("#viewerChoice").textContent'), "Оставить")
        self.mouse("#viewerNext")
        wait(lambda: self.js('$("#viewerName").textContent.includes("Вторая папка")'))
        self.assertEqual(self.js('$("#viewerChoice").textContent'), "В корзину")
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Left)
        wait(lambda: self.js('$("#viewerName").textContent.includes("исходник")'))
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Escape)
        wait(lambda: not self.js('$("#duplicateViewer").open'))
        self.assertTrue(self.js('$("#duplicates").open && $$(".keep :checked").length === 1'))
        (nested / "копия.png").write_bytes(b"changed")
        self.click(".duplicate-row:last-child .preview")
        wait(lambda: self.js('$("#duplicateViewer .preview span").textContent === "Превью недоступно"'))
        self.assertFalse(self.js('$("#duplicateViewer img").hasAttribute("src")'))
        self.click("#duplicateViewer .close")
        with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
            self.click(".duplicate-file")
            wait(lambda: launch.called)
            self.assertEqual(launch.call_args.args[0].toLocalFile(), str(folder))
        self.click("#duplicates .close")
        wait(lambda: not self.js('$("#duplicates").open'))
        self.assertEqual(len(list(folder.rglob("*.png"))), 2)

    def test_preview_scrolling(self):
        from PySide6.QtGui import QImage

        folder = self.root / "large"
        folder.mkdir()
        image = QImage(96, 64, QImage.Format_RGB32)
        image.fill(Qt.red)
        for i in range(80):
            self.assertTrue(image.save(str(folder / f"{i}.png")))
        self.queue.state.update(folder=str(folder), language="en")
        self.app.send("render", self.queue.state)
        self.click("#findDuplicates")
        self.click("#duplicateStart")
        wait(lambda: self.js('$$(".duplicate-row").length === 80 && $(".preview img").naturalWidth === 96'))
        self.assertLess(self.js('$$(".duplicate-row img[src]").length'), 20)
        self.assertFalse(self.js('$(".duplicate-row:last-child img").hasAttribute("src")'))
        self.js('($("#duplicateResults").scrollTop = $("#duplicateResults").scrollHeight)')
        wait(lambda: self.js('$(".duplicate-row:last-child img").naturalWidth === 96'))
        self.assertFalse(self.js('$(".duplicate-row img").hasAttribute("src")'))
        self.click(".duplicate-row:last-child .preview")
        wait(lambda: self.js('$("#viewerPosition").textContent.includes("80 of 80")'))
        self.click("#viewerNext")
        wait(lambda: self.js('$("#viewerPosition").textContent.includes("1 of 80")'))
        self.click("#duplicateViewer .close")
        self.assertGreater(self.js('$("#duplicateResults").scrollTop'), 0)
        self.click("#duplicateCancel")
        wait(lambda: self.js('!$(".duplicate-row") && !$("#duplicateViewer img").hasAttribute("src")'))

    @unittest.skipUnless(shutil.which(str(FFMPEG)), "needs FFmpeg")
    def test_video_playback(self):
        source, silent = self.root / "Ролик #1.mp4", self.root / "Без звука.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=200x360:rate=15:duration=10",
                        "-f", "lavfi", "-i", "anullsrc=d=10", "-c:v", "libx264", "-g", "15",
                        "-c:a", "aac", str(source)], check=True)
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-c", "copy", "-an", str(silent)], check=True)
        self.queue.state["folder"] = str(self.root)
        self.click("#findDuplicates")
        self.click("#duplicateStart")
        wait(lambda: self.js('$$(".duplicate-row").length === 2'))
        self.assertIsNone(self.app.player)
        self.mouse(".duplicate-row .preview")
        wait(lambda: self.js('$("#duplicateViewer").open'))
        self.assertTrue(self.js('$("#videoPlay").offsetWidth > 0'))
        wait(lambda: self.app.player and self.app.player.media.hasAudio())
        player = self.app.player
        self.assertFalse(player.media.isPlaying())
        self.mouse("#videoMute")
        wait(lambda: player.audio.isMuted())
        self.mouse("#videoSurface")
        wait(lambda: player.isVisible() and player.media.position() > 200)
        self.assertTrue(player.sink.videoFrame().isValid())
        self.mouse("#videoPlay")
        wait(lambda: not player.media.isPlaying())
        self.mouse("#videoSeek")
        wait(lambda: 4500 < player.media.position() < 5500)
        self.assertFalse(player.media.isPlaying())
        self.app.resize(670, 510)
        wait(lambda: player.width() == self.js('$("#videoSurface").offsetWidth') < 670)
        self.assertTrue(self.js('$("#duplicateViewer").scrollHeight <= $("#duplicateViewer").clientHeight'))
        self.js('($("#videoSeek").value=9400, $("#videoSeek").dispatchEvent(new Event("change")))')
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Space)
        wait(lambda: player.media.mediaStatus() == player.media.MediaStatus.EndOfMedia)
        wait(lambda: not player.isVisible() and self.js('$("#videoPlay").title') == "Воспроизвести")
        self.mouse("#videoSurface")
        wait(lambda: player.media.isPlaying())
        self.mouse("#viewerNext")
        wait(lambda: self.app.player and self.app.player is not player and self.app.player.media.hasVideo())
        self.assertFalse(self.app.player.media.isPlaying())
        self.assertTrue(self.js('$("#videoMute").disabled'))
        self.assertEqual(self.js('$("#viewerChoice").textContent'), "В корзину")
        self.mouse("#videoPlay")
        wait(lambda: self.app.player.isVisible() and self.app.player.media.isPlaying())
        self.mouse("#viewerBack")
        wait(lambda: self.app.player and self.app.player.media.hasAudio())
        self.assertTrue(self.app.player.audio.isMuted())
        self.mouse("#videoMute")
        wait(lambda: not self.app.player.audio.isMuted())
        self.mouse("#videoPlay")
        wait(lambda: self.app.player.media.isPlaying())
        QTest.keyClick(self.app.focusProxy(), Qt.Key_Escape)
        wait(lambda: self.app.player is None)
        self.assertTrue(self.js('$("#duplicates").open && $$(".keep :checked").length === 1'))
        silent.write_bytes(b"changed")
        self.click(".duplicate-row:last-child .preview")
        wait(lambda: self.js('!$("#videoError").hidden'))
        self.assertIsNone(self.app.player)
        self.click("#duplicateViewer .close")
        self.click("#duplicateCancel")

    def test_many_duplicate_results(self):
        self.click("#findDuplicates")
        files = [dict(id=i, path=f"Папка/{i}.jpg", size=1024) for i in range(1000)]
        for width in (2, 1000):
            groups = [dict(video=False, files=files[i:i+width]) for i in range(0, 1000, width)]
            self.app.send("duplicateView", dict(checked=1000, groups=groups))
            wait(lambda: self.js('$$(".duplicate-file").length > 0'))
            self.assertLess(self.js('$$(".duplicate-file").length'), 1000)
            self.assertIn(str(1000-len(groups)), self.js('$("#duplicateTrash").textContent'))
            for _ in range(20):
                count = self.js('$$(".duplicate-file").length')
                if count == 1000:
                    break
                self.js('($("#duplicateResults").scrollTop = $("#duplicateResults").scrollHeight)')
                wait(lambda: self.js('$$(".duplicate-file").length') > count)
            self.assertEqual(self.js('$$(".duplicate-file").length'), 1000)
            self.assertEqual(self.js('$$(".duplicate-group").length'), len(groups))
            self.assertEqual(self.js('$$(".keep :checked").length'), len(groups))
        self.click("#duplicateCancel")
        wait(lambda: self.js('!$("#duplicates").open'))

    def test_trash_duplicates(self):
        from PySide6.QtGui import QImage

        self.app.resize(670, 510)
        folder = self.root / "Duplicates"
        folder.mkdir()
        for color in ("red", "blue"):
            for width in (320, 640):
                image = QImage(width, width, QImage.Format_RGB32)
                image.fill(Qt.red if color == "red" else Qt.blue)
                self.assertTrue(image.save(str(folder / f"{color}-{width}.png")))
        self.queue.state["folder"] = str(folder)
        self.click("#findDuplicates")
        self.click("#duplicateStart")
        wait(lambda: self.js('$$(".keep :checked").length === 2'))
        self.assertIn("640×640", self.js('$(".duplicate-file").textContent'))
        self.assertTrue(self.js('$("#duplicates").scrollHeight <= $("#duplicates").clientHeight'))
        with patch("duplicates.QFile") as qt:
            self.app.message(dict(action="duplicate_trash", token="stale", ids=[0]))
            self.assertFalse(self.app.trashing)
            self.mouse(".keep input")
            wait(lambda: self.js('$("#duplicateNote").textContent.includes("другой файл")'))
            self.assertEqual(self.js('$$(".keep :checked").length'), 2)
            self.click(".duplicate-group .duplicate-row:last-child input")
            self.assertIn("· 1 (", self.js('$("#duplicateTrash").textContent'))
            self.click(".duplicate-group:last-child .duplicate-row:last-child input")
            self.assertTrue(self.js('$("#duplicateTrash").disabled'))
            self.click(".keep input")
            self.assertFalse(self.js('$("#duplicateTrash").disabled'))
            qt.moveToTrash.assert_not_called()
            destination = self.root / "trash.png"
            qt.moveToTrash.side_effect = lambda name: Path(name).rename(destination) is not None
            self.mouse("#duplicateTrash")
            wait(lambda: self.js('$("#duplicateStatus").textContent.includes("В корзине — 1")'))
            self.assertTrue(self.js('$("#duplicateTrash").hidden'))
            self.assertEqual(qt.moveToTrash.call_count, 1)
            self.assertEqual(QImage(str(destination)).width(), 640)
            self.assertEqual(len(list(folder.glob("*.png"))), 3)
            self.click("#duplicateStart")
            wait(lambda: self.js('$$(".duplicate-group").length === 1'))
            self.assertEqual(self.js('$$(".duplicate-file").length'), 2)
            self.click("#duplicateCancel")

    def test_trash_stop_and_failure(self):
        from PySide6.QtGui import QImage

        image = QImage(120, 80, QImage.Format_RGB32)
        image.fill(Qt.blue)
        for i in range(4):
            self.assertTrue(image.save(str(self.root / f"{i}.png")))
        self.queue.state.update(folder=str(self.root), language="en")
        self.app.send("render", self.queue.state)
        self.click("#findDuplicates")
        self.click("#duplicateStart")
        wait(lambda: self.js('$$(".duplicate-row").length === 4'))
        self.assertIn("Move to trash · 3", self.js('$("#duplicateTrash").textContent'))
        hold = threading.Event()
        with patch("duplicates.QFile") as qt:
            qt.moveToTrash.side_effect = lambda _: hold.wait(5) and False
            try:
                self.click("#duplicateTrash")
                wait(lambda: qt.moveToTrash.called and self.js('$("#duplicateCancel").textContent === "Stop"'))
                self.assertFalse(self.app.close())
                self.click("#duplicateCancel")
                wait(lambda: self.app.duplicates.cancel.is_set())
            finally:
                hold.set()
            wait(lambda: self.js('$("#duplicateStatus").textContent.includes("Stopped.")'))
            self.assertIn("Could not move to trash — 1", self.js('$("#duplicateNote").textContent'))
            self.assertEqual(qt.moveToTrash.call_count, 1)
            self.assertEqual(len(list(self.root.glob("*.png"))), 4)
        self.click("#duplicateCancel")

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
                   phase="preparing", prepared=307, total=715, count=0, size=0, total_bytes=9*1024**3, percent=0)
        self.js(f'dock.render({json.dumps(dict(self.queue.state, jobs=[job]))})')
        self.assertTrue(self.js('!!$(".info .activity")'))
        self.assertIn("715", self.js('$(".info").innerText'))
        self.assertIn("9 ГБ", self.js('$(".info").innerText'))
        self.assertNotIn("Проверка", self.js('$("article").innerText'))
        self.assertIn("307 из 715", self.js('$(".activity").innerText'))
        self.assertAlmostEqual(self.js('$("progress").position'), 307/715)
        self.assertNotIn("0%", self.js('$("article").innerText'))
        self.assertTrue(self.js('!!$(".running [title=Пауза]")'))
        self.assertTrue(self.js('$(".activity").getBoundingClientRect().bottom <= $("progress").getBoundingClientRect().top'))
        self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))
        self.js(f'dock.render({json.dumps(dict(self.queue.state, language="en", jobs=[job]))})')
        self.assertIn("307 of 715", self.js('$(".activity").innerText'))
        job.update(phase="receiving", prepared=None, current="test.jpg", count=7, size=96*1024**2, percent=1)
        self.js(f'dock.render({json.dumps(dict(self.queue.state, jobs=[job]))})')
        self.assertIn("7 из 715", self.js('$(".meta").innerText'))
        self.assertIn("96 МБ из 9 ГБ", self.js('$(".meta").innerText'))
        self.assertEqual(self.js('$(".pill").innerText'), "1%")
        self.assertAlmostEqual(self.js('$("progress").position'), .01)
        self.assertNotIn("307", self.js('$(".activity").innerText'))

    def test_existing_album_files(self):
        self.app.resize(670, 510)
        job = dict(url="https://bunkr.cr/a/example", id="1", status="running", kind="all",
                   phase="checking", total=898, count=13, existing=122, size=14788786,
                   total_bytes=1900000000, percent=15)
        for language, expected in [("ru", ["Проверяю файлы", "135 из 898", "Скачано 13", "Уже на диске 122"]),
                                   ("en", ["Checking files", "135 of 898", "13 downloaded", "122 already on disk"])]:
            self.js(f'dock.render({json.dumps(dict(self.queue.state, language=language, jobs=[job]))})')
            for label in expected:
                self.assertIn(label, self.js('$("article").innerText'))
            self.assertEqual(self.js('$(".pill").innerText'), "15%")
            self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))

    def test_missing_file_retry(self):
        self.queue.add(self.base + "/missing.svg\n" + self.base + "/next.svg", "images")
        wait(lambda: self.queue.jobs[-1]["status"] == "done")
        self.assertIn("Не скачано 1", self.js('$(".error .meta").innerText'))
        self.assertIn("Скачано 1", self.js('$(".done .meta").innerText'))
        saved = json.loads(self.queue.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["jobs"][0]["failed"], 1)
        self.server.restored = True
        self.mouse(".error [data-action=retry]")
        wait(lambda: self.js('$$("article.done").length === 2'))
        self.assertNotIn("Не скачано", self.js('document.body.innerText'))

    def test_partial_download_summary(self):
        self.app.resize(670, 510)
        job = dict(url="https://example.org/a/test", id="1", status="partial", kind="all",
                   count=13, existing=122, failed=2, skipped=3, size=14788786,
                   message="Файл или страница не найдены.")
        for language, labels in [("ru", ["Скачано 13", "Уже на диске 122", "Не скачано 2", "Пропущено 3",
                                         "Частично", "Файл или страница не найдены."]),
                                 ("en", ["13 downloaded", "122 already on disk", "2 failed", "3 skipped",
                                         "Partial", "File or page not found."])]:
            self.js(f'dock.render({json.dumps(dict(self.queue.state, language=language, jobs=[job]))})')
            for label in labels:
                self.assertIn(label, self.js('$("article").innerText'))
            self.assertTrue(self.js('!!$(".partial [data-action=retry]")'))
            self.assertTrue(self.js('document.documentElement.scrollWidth <= innerWidth'))
        job.update(status="error", count=0, size=0, existing=0, failed=0, skipped=0, link_errors=1)
        self.js(f'dock.render({json.dumps(dict(self.queue.state, jobs=[job]))})')
        self.assertIn("Недоступных ссылок 1", self.js('$(".meta").innerText'))
        self.assertNotIn("Не скачано", self.js('$(".meta").innerText'))

    def test_current_filename_without_hover_popup(self):
        filename = "3024x4032_" + "a" * 70 + ".jpg"
        job = dict(url="https://example.org/a/test", id="1", status="running", kind="images",
                   phase="receiving", current=filename)
        self.js(f'dock.render({json.dumps(dict(self.queue.state, jobs=[job]))})')
        self.assertEqual(self.js('$(".activity .current").textContent'), filename)
        self.assertFalse(self.js('!!$(".activity .current").closest("[title]")'))
        self.assertTrue(self.js('!!$(".running [title=Пауза]")'))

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

    def test_prioritize_and_resume(self):
        self.queue.add("\n".join(self.base + url for url in ("/stream.svg", "/later.svg", "/first.svg")), "images")
        original, later, selected = self.queue.jobs
        wait(lambda: original.get("size", 0) > 0)
        worker = self.queue.process
        self.assertTrue(self.js('!!$(".waiting [data-action=prioritize]")'))
        self.click(".waiting:last-child [data-action=prioritize]")
        wait(lambda: selected["status"] == "running")
        self.assertEqual(original["status"], "deferred")
        self.assertEqual(later["status"], "waiting")
        self.assertEqual(self.js('$("article .name").innerText'), "first.svg")
        self.assertIsNone(worker.poll())
        wait(lambda: selected["status"] == "done" and original["status"] == "running")
        self.assertIs(self.queue.process, worker)
        self.assertEqual(later["status"], "waiting")
        wait(lambda: later["status"] == "done")
        self.assertEqual(original["status"], "done")
        self.assertEqual((Path(original["directory"]) / "stream.svg").read_bytes(),
                         (WEB / "logo.svg").read_bytes() * 12000)

    def test_priority_error_stop_and_manual_pause(self):
        self.queue.add("\n".join(self.base + url for url in ("/slow.svg", "/missing.svg", "/slow2.svg")), "images")
        original, missing, selected = self.queue.jobs
        worker = self.queue.process
        self.queue.action("prioritize", missing["id"])
        self.assertEqual(missing["status"], "running")
        wait(lambda: missing["status"] == "error" and original["status"] == "running")
        self.assertIs(self.queue.process, worker)
        self.queue.action("pause", original["id"])
        self.queue.action("prioritize", selected["id"])
        self.assertEqual(selected["status"], "running")
        self.queue.action("stop", selected["id"])
        wait(lambda: original["status"] == "paused")
        self.assertIs(self.queue.process, worker)
        self.queue.action("resume", original["id"])
        self.assertEqual(original["status"], "running")

    def test_switch_back_and_stop_interrupted(self):
        self.queue.add("\n".join(self.base + url for url in ("/slow.svg", "/slow2.svg", "/slow3.svg")), "images")
        a, b, c = self.queue.jobs
        worker = self.queue.process
        for target in (b, c, a):
            self.queue.action("prioritize", target["id"])
            self.assertEqual(target["status"], "running")
        self.assertIs(self.queue.process, worker)
        self.queue.action("stop", b["id"])
        self.assertIsNone(worker.poll())
        self.queue.action("stop", a["id"])
        wait(lambda: c["status"] == "running")
        self.assertEqual(b["status"], "stopped")
        self.assertFalse(self.queue.deferred)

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
        wait(lambda: self.js('!$("#kindMenu").hidden'))
        self.mouse('[data-kind="videos"]')
        wait(lambda: self.js('$("#kind").textContent') == "Только видео")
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
        wait(lambda: self.js('!$("#kindMenu").hidden'))
        self.click('[data-kind="images"]')
        destination = self.root / "Отдельная папка"
        destination.mkdir()

        self.pick_directory("#folder", destination)
        wait(lambda: self.queue.state["folder"] == str(destination))
        self.click("#catalog")
        self.js('($("#sites input").value = "redgif", searchSites())')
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
