"""Plan and move local photos and videos without replacing existing files."""

import errno
import itertools
import json
import math
import os
import shutil
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path

from cyberdrop_dl.constants import FileExt

from downloads import CHILD_FLAGS, ROOT
from file_history import FileHistory, stamp

PHOTOS = FileExt.IMAGE | {".heif", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".rw2", ".orf"}
VIDEOS = (FileExt.VIDEO - {".mp2", ".swf", ".m4p"}) | {".3g2", ".asf", ".mxf", ".divx"}
GROUPS = ("Видео/До 15 с", "Видео/Свыше 15 до 45 с", "Видео/Дольше 45 с", "Видео/Длительность неизвестна")
PROBE = ROOT / "media" / ("ffprobe.exe" if os.name == "nt" else "ffprobe")


def probe(path):
    """Duration in seconds, None for unreadable video, zero for non-video."""
    try:
        result = subprocess.run(
            [PROBE if PROBE.is_file() else "ffprobe", "-v", "error", "-protocol_whitelist", "file",
             "-select_streams", "V:0", "-show_entries", "stream=index,duration:format=duration",
             "-of", "json", str(path)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=12, check=True, creationflags=CHILD_FLAGS)
        info = json.loads(result.stdout)
        if not info.get("streams"):
            return 0
        for field in (info.get("format", {}), info["streams"][0]):
            value = field.get("duration")
            if value and value != "N/A":
                seconds = float(value)
                if math.isfinite(seconds) and seconds > 0:
                    return seconds
    except FileNotFoundError:
        raise ValueError("Для определения длительности нужен FFprobe. Отключите деление по длительности или установите FFmpeg.") from None
    except (subprocess.SubprocessError, ValueError):
        pass
    return None


def group_for(path, split):
    ext = path.suffix.lower()
    if ext in PHOTOS:
        return "Фото"
    if ext not in VIDEOS:
        return None
    if not split and ext != ".ts":
        return "Видео"
    seconds = probe(path)
    if seconds == 0 or (seconds is None and ext == ".ts"):
        return None
    if not split:
        return "Видео"
    if seconds is None:
        return GROUPS[3]
    return GROUPS[0] if seconds <= 15 else GROUPS[1] if seconds <= 45 else GROUPS[2]


def move_exclusive(source, folder, original):
    if source.resolve(strict=True) != source or stamp(source) != original:
        raise OSError("Source changed")
    for number in itertools.count():
        name = f"{source.stem} ({number}){source.suffix}" if number else source.name
        target = folder / name
        try:
            # Linking first gives an atomic no-overwrite check, including on POSIX.
            try:
                os.link(source, target)
            except OSError as exc:
                if (exc.errno not in (errno.EXDEV, errno.ENOTSUP, errno.EPERM, errno.ENOSYS)
                        and getattr(exc, "winerror", None) not in (1, 50)):
                    raise
                # Some removable drives and mounted subfolders do not support hard links.
                with source.open("rb") as src, target.open("xb") as dst:
                    try:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                        dst.flush()
                        os.fsync(dst.fileno())
                        shutil.copystat(source, target)
                    except OSError:
                        dst.close()
                        target.unlink()
                        raise
        except FileExistsError:
            continue
        if stamp(source) != original or stamp(target)[2] != original[2]:
            raise OSError("Source changed during move")
        source.unlink()
        return target


class SortPlan:
    def __init__(self, root, split, translate=str):
        self.root = Path(root).resolve()
        self.split = split
        self.cancel = threading.Event()
        self.moves = []
        groups = ("Фото", *GROUPS) if split else ("Фото", "Видео")
        self.destinations = {group: translate(group) for group in groups}
        self.groups = self.destinations.values()
        self.last_update = 0

    def _progress(self, callback, index, name):
        now = time.monotonic()
        if callback and now - self.last_update >= .15:
            self.last_update = now
            callback(index, name)

    def scan(self, progress=None):
        counts = dict.fromkeys(self.groups, 0)
        failed = unchanged = seen = 0
        self.moves.clear()

        def inaccessible(_):
            nonlocal failed
            failed += 1

        for directory, dirs, names in self.root.walk(on_error=inaccessible):
            if self.cancel.is_set():
                break
            dirs[:] = sorted(d for d in dirs if not (directory / d).is_junction())
            for name in sorted(names):
                if self.cancel.is_set():
                    break
                source = directory / name
                if source.is_symlink() or source.is_junction() or not source.is_file():
                    continue
                try:
                    original = stamp(source)
                    seen += 1
                    self._progress(progress, seen, name)
                    group = group_for(source, self.split)
                except OSError:
                    failed += 1
                    continue
                if group:
                    group = self.destinations[group]
                    if directory == self.root / group:
                        unchanged += 1
                    else:
                        counts[group] += 1
                        self.moves.append((source, group, original))
        if self.cancel.is_set():
            self.moves.clear()
        return dict(counts=counts, failed=failed, unchanged=unchanged)

    def move(self, progress=None, history_path=None):
        with closing(FileHistory(history_path)) as history:
            return self._move(progress, history)

    def _move(self, progress, history):
        counts = dict.fromkeys(self.groups, 0)
        failed = renamed = 0
        for index, (source, group, original) in enumerate(self.moves):
            if self.cancel.is_set():
                break
            self._progress(progress, index, source.name)
            folder = self.root / group
            try:
                if folder.resolve() != folder:
                    raise OSError("Destination redirected")
                folder.mkdir(parents=True, exist_ok=True)
                if folder.resolve(strict=True) != folder:
                    raise OSError("Destination redirected")
                target = move_exclusive(source, folder, original)
                history.moved(source, original, target)
                renamed += target.name != source.name
                counts[group] += 1
            except OSError:
                failed += 1
        return dict(counts=counts, failed=failed, renamed=renamed)
