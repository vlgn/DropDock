"""DropDock desktop window for Linux, macOS and Windows."""
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Older Linux shortcuts invoke /usr/bin/python3 directly, outside the installed environment.
if __name__ == "__main__" and sys.platform.startswith("linux") and sys.prefix == sys.base_prefix:
    python = Path(__file__).resolve().parent / ".venv/bin/python"
    if python.is_file() and python != Path(sys.executable):
        os.execv(python, [str(python), "-E", "-s", "-B", *sys.argv])

from PySide6.QtCore import QLocale, QObject, QStandardPaths, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from downloads import ACTIVE, CHILD_FLAGS, ENGINE, ROOT, Queue
from duplicates import DuplicateScan
from sorter import SortPlan

WEB = ROOT / "ui"
PAGE = QUrl.fromLocalFile(str(WEB / "index.html"))
ENGLISH = json.loads((WEB / "en.json").read_text(encoding="utf-8"))


def state_path():
    if sys.platform.startswith("linux"):
        return Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state")) / "dropdock/queue.json"
    return Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "queue.json"


class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, is_main_frame):
        return is_main_frame and url == PAGE


class Bridge(QObject):
    @Slot(str)
    def message(self, data):
        self.parent().message(json.loads(data))


class VideoSurface(QWidget):
    """Draw decoded frames in the gallery, with playback controls in the web view."""

    def __init__(self, window, token, index):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink

        super().__init__(window)
        self.token, self.index = token, index
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.media = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setMuted(window.video_muted)
        self.sink = QVideoSink(self)
        self.options = QVideoFrame.PaintOptions()
        self.options.backgroundColor = QColor("#0e121c")
        self.media.setAudioOutput(self.audio)
        self.media.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.frame_changed, Qt.QueuedConnection)
        self.media.playbackStateChanged.connect(self.report, Qt.QueuedConnection)
        self.media.positionChanged.connect(self.report, Qt.QueuedConnection)
        self.media.durationChanged.connect(self.report, Qt.QueuedConnection)
        self.media.errorOccurred.connect(self.report, Qt.QueuedConnection)

    @Slot()
    def frame_changed(self):
        if (self.parent().player is self and self.media.playbackState() != self.media.PlaybackState.StoppedState
                and self.sink.videoFrame().isValid()):
            if not self.isVisible():
                self.show()
                self.raise_()
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.sink.videoFrame().paint(painter, self.rect(), self.options)

    @Slot()
    def report(self):
        if self.parent().player is not self:
            return
        failed = not self.media.isAvailable() or self.media.error() != self.media.Error.NoError
        if failed or self.media.playbackState() == self.media.PlaybackState.StoppedState:
            self.hide()
        self.parent().send("playerState", dict(token=self.token, id=self.index, failed=failed,
                                              playing=self.media.isPlaying(), position=self.media.position(),
                                              duration=self.media.duration(), muted=self.audio.isMuted()))


class DropDock(QWebEngineView):
    posted = Signal(object, tuple)

    def __init__(self, path=None):
        super().__init__()
        self.setWindowTitle("DropDock")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowIcon(QIcon(str(WEB / "logo.svg")))
        self.setMinimumSize(670, 510)
        self.resize(1024, 795)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.posted.connect(self.deliver)
        self.sort_plan = None
        self.sort_state = "idle"
        self.duplicates = None
        self.player = None
        self.video_muted = False
        self.previews = ThreadPoolExecutor(max_workers=2)
        self.trashing = False
        self.exit_confirmed = False
        folder = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        self.queue = Queue(path or state_path(), Path(folder) / "DropDock", self.dispatch,
                           lambda state: self.send("render", state))
        if not self.queue.path.exists() and QLocale().language() != QLocale.Russian:
            self.queue.state["language"] = "en"
        self.setPage(LocalPage(self))
        self.apply_theme(self.queue.state["theme"])
        self.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        self.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows, False)
        self.bridge = Bridge(self)
        self.channel = QWebChannel(self)
        self.channel.registerObject("desktop", self.bridge)
        self.page().setWebChannel(self.channel)
        self.load(PAGE)

    def localized(self, text):
        return ENGLISH[text] if self.queue.state["language"] == "en" else text

    def apply_theme(self, theme):
        dark = theme == "dark"
        QApplication.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        self.page().setBackgroundColor(QColor("#10141e" if dark else "#f6f7fb"))

    def dispatch(self, callback, *args):
        if not self.queue.closed:
            self.posted.emit(callback, args)

    @Slot(object, tuple)
    def deliver(self, callback, args):
        if not self.queue.closed:
            callback(*args)

    def send(self, name, data=None):
        if not self.queue.closed:
            self.page().runJavaScript(f"window.dock?.{name}({json.dumps(data)})")

    def load_sites(self):
        try:
            sites = json.loads(subprocess.check_output([*ENGINE, "--sites"], cwd=ROOT, timeout=30,
                                                       creationflags=CHILD_FLAGS))
        except (OSError, ValueError, subprocess.SubprocessError):
            self.dispatch(self.send, "error", "Не удалось загрузить список сайтов.")
        else:
            self.dispatch(self.send, "sites", sites)

    def message(self, msg):
        if self.url() != PAGE or self.queue.closed:
            return
        action, key = msg["action"], msg.get("id")
        try:
            match action:
                case "ready":
                    self.send("translations", ENGLISH)
                    self.send("render", self.queue.state)
                    threading.Thread(target=self.load_sites, daemon=True).start()
                case "exit":
                    self.exit_confirmed = True
                    if not self.close():
                        self.exit_confirmed = False
                case "language" if msg.get("language") in ("ru", "en"):
                    self.queue.state["language"] = msg["language"]
                    self.queue.save()
                case "theme":
                    state = self.queue.state
                    state["theme"] = "light" if state["theme"] == "dark" else "dark"
                    self.apply_theme(state["theme"])
                    self.queue.save()
                case "paste":
                    self.send("paste", QApplication.clipboard().text())
                case "folder" | "cookies":
                    self.choose(action)
                case "sort_folder" | "sort_scan" | "sort_move" | "sort_stop" | "sort_open" | "sort_reset":
                    self.sort_action(action, msg.get("split") is True)
                case "duplicate_folder" | "duplicate_scan" | "duplicate_open" | "duplicate_close" | "duplicate_stop":
                    self.duplicate_action(action, key)
                case "duplicate_trash":
                    self.trash_duplicates(msg.get("token"), msg.get("ids"))
                case "duplicate_video":
                    self.video_action(msg)
                case "duplicate_preview":
                    scan = self.duplicates
                    if scan and scan.token and msg.get("token") == scan.token and not self.trashing:
                        self.previews.submit(self.load_preview, scan, scan.token, key, msg.get("large") is True)
                case "forget":
                    self.queue.state["cookies"] = ""
                    self.queue.save()
                case "open":
                    self.open_folder(key)
                case "source":
                    job = self.queue.find(key)
                    if job:
                        url = QUrl(job.get("source", job["url"]), QUrl.StrictMode)
                        if (not url.isValid() or url.scheme() not in ("http", "https") or not url.host()
                                or url.userInfo() or not QDesktopServices.openUrl(url)):
                            self.send("error", "Не удалось открыть ссылку в браузере.")
                case "add":
                    self.queue.add(msg["text"], msg["kind"])
                    self.send("added")
                case "stop" | "pause" | "resume" | "prioritize" | "retry" | "remove" | "clear":
                    self.queue.action(action, key)
        except ValueError as exc:
            self.send("error", str(exc))
        except OSError:
            self.send("error", "Не удалось сохранить очередь. Проверьте место на диске.")

    def duplicate_action(self, action, key):
        scan = self.duplicates
        if self.trashing or action == "duplicate_stop":
            if self.trashing and action == "duplicate_stop":
                scan.stop()
            return
        if action == "duplicate_close":
            self.stop_video()
            if scan:
                scan.stop()
            self.duplicates = None
            return
        if action == "duplicate_open":
            folder = scan.folder(key) if scan else None
            if not folder or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self.send("duplicateView", dict(error="Не удалось открыть выбранную папку."))
            return
        root = scan.root if scan else Path(self.queue.state["folder"])
        if action == "duplicate_folder" or not root.is_dir():
            selected = QFileDialog.getExistingDirectory(self, self.localized("Поиск дубликатов"),
                                                        str(root if root.is_dir() else root.parent))
            if not selected:
                return
            root = Path(selected)
        if scan:
            self.stop_video()
            scan.stop()
        scan = self.duplicates = DuplicateScan(root)
        self.send("duplicateView", dict(folder=str(root), busy=action == "duplicate_scan"))
        if action == "duplicate_folder":
            return

        def update(data):
            if self.duplicates is scan:
                self.send("duplicateView", data)

        def run():
            result = scan.run(lambda index, total: self.dispatch(update, dict(index=index, total=total)))
            self.dispatch(update, result)

        threading.Thread(target=run, daemon=True).start()

    def load_preview(self, scan, token, key, large):
        data = scan.preview(token, key, large)
        if token == scan.token and not scan.cancel.is_set():
            self.dispatch(self.send, "duplicatePreview", dict(token=token, id=key, large=large, data=data))

    def stop_video(self):
        if self.player:
            player, self.player = self.player, None
            player.hide()
            player.media.stop()
            player.media.setSource(QUrl())
            player.deleteLater()

    def video_action(self, msg):
        scan = self.duplicates
        token, index, op = msg.get("token"), msg.get("id"), msg.get("op")
        if not scan or not token or token != scan.token or type(index) is not int or self.trashing:
            return
        if op == "open":
            self.stop_video()
            if not scan.folder(index) or not scan.matches[index][2]:
                self.send("playerState", dict(token=token, id=index, failed=True))
                return
            try:
                self.player = VideoSurface(self, token, index)
            except ImportError:
                self.send("playerState", dict(token=token, id=index, failed=True))
                return
            self.player.media.setSource(QUrl.fromLocalFile(str(scan.matches[index][0])))
            self.player.report()
        player = self.player
        if not player or player.index != index:
            return
        if op in ("open", "place"):
            rect = msg.get("rect")
            if isinstance(rect, list) and len(rect) == 4 and all(type(n) is int and 0 <= n < 65536 for n in rect):
                player.setGeometry(*rect)
        elif op == "toggle":
            if player.media.isPlaying():
                player.media.pause()
            else:
                player.media.play()
        elif op == "seek" and type(msg.get("ms")) is int:
            if player.media.playbackState() == player.media.PlaybackState.StoppedState:
                player.media.pause()
            player.media.setPosition(max(0, min(player.media.duration(), msg["ms"])))
        elif op == "mute":
            self.video_muted = not self.video_muted
            player.audio.setMuted(self.video_muted)
            player.report()
        elif op == "close":
            self.stop_video()

    def trash_duplicates(self, token, ids):
        if self.trashing:
            return
        scan = self.duplicates
        invalid = "Результаты устарели. Проверьте папку снова."
        if not scan or not token or token != scan.token:
            self.send("duplicateView", dict(error=invalid))
            return
        self.stop_video()
        self.trashing = True
        self.send("duplicateView", dict(busy=True, trashing=True))

        def progress(index, total):
            self.dispatch(self.send, "duplicateView", dict(index=index, total=total, trashing=True))

        def finish(result):
            self.trashing = False
            self.send("duplicateView", result)

        def run():
            try:
                result = scan.trash(ids, progress)
            except ValueError:
                result = dict(error=invalid, reset=True)
            self.dispatch(finish, result)

        threading.Thread(target=run, daemon=False).start()

    def sort_action(self, action, split):
        plan = self.sort_plan
        if self.sort_state in ("scan", "move"):
            if action == "sort_stop":
                plan.cancel.set()
            return
        if action == "sort_reset":
            self.sort_plan = None
            self.sort_state = "idle"
            return
        if action == "sort_folder":
            start = plan.root if plan else Path(self.queue.state["folder"])
            selected = QFileDialog.getExistingDirectory(self, self.localized("Выберите папку для сортировки"),
                                                        str(start if start.is_dir() else start.parent))
            if not selected:
                return
            plan = SortPlan(selected, split, self.localized)
        elif not plan:
            return
        elif action == "sort_scan":
            plan = SortPlan(plan.root, split, self.localized)
        elif action == "sort_open":
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(plan.root))):
                self.send("sortNotice", "Не удалось открыть выбранную папку.")
            return
        elif action != "sort_move" or self.sort_state != "preview" or not plan.moves or plan.split != split:
            return

        self.sort_plan = plan
        moving = action == "sort_move"
        self.sort_state = "move" if moving else "scan"
        self.send("sortView", dict(stage=self.sort_state, folder=str(plan.root), total=len(plan.moves)))

        def progress(index, name):
            self.dispatch(self.send, "sortProgress", dict(index=index, name=name))

        def run():
            try:
                result = plan.move(progress, self.queue.history_path) if moving else plan.scan(progress)
                stage = "done" if moving else "preview"
                if plan.cancel.is_set():
                    stage = "stopped" if moving else "cancelled"
            except (ValueError, OSError) as exc:
                stage = "cancelled"
                result = dict(error=str(exc) if isinstance(exc, ValueError) else "Проверьте доступ к папке.")
            self.dispatch(self.finish_sort, stage, result)

        threading.Thread(target=run, daemon=not moving).start()

    def finish_sort(self, stage, result):
        self.sort_state = stage
        self.send("sortView", dict(stage=stage, **result))
        if stage != "preview":
            self.sort_plan.moves.clear()

    def choose(self, field):
        if field == "folder":
            folder = Path(self.queue.state["folder"])
            selected = QFileDialog.getExistingDirectory(self, self.localized("Куда сохранять файлы"),
                                                        str(folder if folder.is_dir() else folder.parent))
        else:
            selected, _ = QFileDialog.getOpenFileName(self, self.localized("Выберите cookies.txt в формате Netscape"),
                                                      "", "Cookies (*.txt)")
        if selected:
            self.queue.state[field] = str(Path(selected))
            self.queue.save()

    def open_folder(self, key):
        job = self.queue.find(key)
        path = Path(job.get("directory", job["folder"]) if job else self.queue.state["folder"])
        try:
            if not job:
                path.mkdir(exist_ok=True, parents=True)
            if path.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                return
        except OSError:
            pass
        self.send("error", "Не удалось открыть папку. Проверьте, что она доступна.")

    def closeEvent(self, event):
        if self.trashing:
            self.send("duplicateView", dict(error="Дождитесь окончания удаления или нажмите «Остановить»."))
            event.ignore()
            return
        if self.sort_state == "move":
            self.send("sortNotice", "Дождитесь окончания сортировки или нажмите «Остановить».")
            event.ignore()
            return
        if not self.exit_confirmed and any(j["status"] in ACTIVE for j in self.queue.jobs):
            event.ignore()
            self.send("confirmExit")
            return
        if self.sort_state == "scan":
            self.sort_plan.cancel.set()
        self.stop_video()
        if self.duplicates:
            self.duplicates.stop()
        self.previews.shutdown(wait=False, cancel_futures=True)
        self.queue.close()
        event.accept()


def main():
    os.umask(0o077)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("DropDock")
    app.setDesktopFileName("app.dropdock.Desktop")
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    name = "dropdock-" + str(os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user"))
    client = QLocalSocket()
    client.connectToServer(name)
    if client.waitForConnected(500):
        return 0
    QLocalServer.removeServer(name)
    if not server.listen(name):
        raise RuntimeError(server.errorString())
    window = DropDock()

    def present():
        server.nextPendingConnection().close()
        window.showNormal() if window.isMinimized() else window.show()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(present)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
