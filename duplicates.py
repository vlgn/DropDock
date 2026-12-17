"""Read-only comparison of local images and video frames."""
import json
import math
import os
import subprocess
import threading
import time
from functools import cache, lru_cache
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from downloads import CHILD_FLAGS, ROOT
from file_history import stamp
from sorter import PHOTOS, VIDEOS, PROBE

_binary = ROOT / "media" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
FFMPEG = _binary if _binary.is_file() else "ffmpeg"


def pixels(image, side):
    scaled = image.scaled(side, side, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    converted = scaled.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    return bytes(converted.constBits())


def photo(path):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    if reader.supportsAnimation() and reader.imageCount() != 1:
        return None
    size = reader.size()
    if not size.isValid() or size.isEmpty():
        raise ValueError
    if max(size.width(), size.height()) > 512:
        reader.setScaledSize(size.scaled(QSize(512, 512), Qt.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError
    return image


def similar(a, b, limit):
    return math.dist(a, b) <= limit * math.sqrt(len(a))


def same_photo(a, b):
    # Recheck details in small tiles so a local edit cannot hide in a low overall error.
    if a == b:
        return True
    if not similar(a, b, 3.5):
        return False
    stride = 192 * 4
    for top in range(0, 192 * stride, 16 * stride):
        for x in range(0, stride, 64):
            indexes = range(top + x, top + x + 16 * stride, stride)
            if sum(math.dist(a[i:i+64], b[i:i+64])**2 for i in indexes) > 12**2 * 16 * 64:
                return False
    return True


class DuplicateScan:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.cancel = threading.Event()
        self.matches = []
        self.comparison = None

    def stop(self):
        self.cancel.set()
        proc = self.comparison
        if proc and proc.poll() is None:
            proc.kill()

    def folder(self, index):
        if type(index) is int and 0 <= index < len(self.matches):
            path, original = self.matches[index]
            try:
                if path.resolve(strict=True) == path and stamp(path) == original:
                    return path.parent
            except OSError:
                pass
        return None

    def _read(self, args, timeout):
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=CHILD_FLAGS) as proc:
            deadline = time.monotonic() + timeout
            while not self.cancel.is_set() and time.monotonic() < deadline:
                try:
                    output, _ = proc.communicate(timeout=.25)
                    if proc.returncode:
                        raise ValueError
                    return output
                except subprocess.TimeoutExpired:
                    continue
            proc.kill()
            proc.communicate()
            raise ValueError

    def _video(self, path):
        data = self._read([PROBE if PROBE.is_file() else "ffprobe", "-v", "error", "-protocol_whitelist", "file",
                           "-select_streams", "V:0", "-show_entries", "stream=width,height,duration:format=duration",
                           "-of", "json", path], 15)
        info = json.loads(data)
        streams = info.get("streams")
        if not streams or not streams[0].get("height") or not streams[0].get("width"):
            raise ValueError
        stream = streams[0]
        seconds = float(stream.get("duration") or info.get("format", {}).get("duration") or 0)
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError
        return seconds, stream["width"] / stream["height"]

    def _frame(self, path, position):
        thumb = self._read([FFMPEG, "-v", "error", "-threads", "2", "-protocol_whitelist", "file",
                            "-ss", str(position), "-i", path,
                            "-map", "0:V:0", "-frames:v", "1", "-vf", "scale=16:16:flags=area",
                            "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], 20)
        if len(thumb) != 16 * 16 * 3:
            raise ValueError
        return thumb

    def _stream(self, path, seconds):
        return self._read([FFMPEG, "-v", "error", "-xerror", "-protocol_whitelist", "file", "-i", path,
                           "-map", "0:V:0", "-c:v", "copy", "-f", "hash", "-hash", "sha256", "-"],
                          max(45, seconds))

    def _same_video(self, a, b, duration):
        # Compare the entire timeline in color. Audio, tags and container bytes are ignored.
        args = [FFMPEG, "-v", "error", "-xerror", "-filter_complex_threads", "2"]
        for path in (a, b):
            args.extend(["-threads", "2", "-protocol_whitelist", "file", "-i", path])
        norm = "settb=AVTB,setpts=PTS-STARTPTS,scale=192:192:flags=area,format=yuv444p,setsar=1"
        graph = f"[0:V:0]{norm}[a];[1:V:0]{norm}[b];[a][b]psnr=stats_file=-:ts_sync_mode=nearest"
        args.extend(["-filter_complex", graph, "-an", "-sn", "-f", "null", "-"])
        # Read one score per frame. A long clip must not accumulate a full log in RAM.
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=CHILD_FLAGS) as proc:
            self.comparison = proc
            timer = threading.Timer(max(60, duration * 4), proc.kill)
            timer.start()
            try:
                total = frames = 0
                for line in proc.stdout:
                    error = float(line.split(b"mse_avg:", 1)[1].split()[0])
                    if self.cancel.is_set() or error > 36:
                        return False
                    total += error
                    frames += 1
                if proc.wait() or not frames:
                    raise ValueError
                return total <= 12 * frames
            finally:
                timer.cancel()
                self.comparison = None
                if proc.poll() is None:
                    proc.kill()

    def run(self, progress=None):
        self.matches.clear()
        checked = failed = 0
        entries, inodes = [], set()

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
                path = directory / name
                if path.suffix.lower() not in PHOTOS | VIDEOS or path.is_symlink() or path.is_junction():
                    continue
                try:
                    original = stamp(path)
                except OSError:
                    failed += 1
                    continue
                if original[1] and original[:2] in inodes:
                    continue
                inodes.add(original[:2])
                entries.append((path, original))

        @lru_cache(maxsize=32)
        def reference(path):
            return pixels(photo(path), 192)

        # Keep tiny samples for this scan so large sets never seek the same frame repeatedly.
        frame = cache(self._frame)
        stream = cache(self._stream)
        buckets = {}
        last = 0
        for index, (path, original) in enumerate(entries):
            if progress and time.monotonic() - last >= .15:
                last = time.monotonic()
                progress(index, len(entries))
            if self.cancel.is_set():
                break
            try:
                if path.resolve(strict=True) != path or stamp(path) != original:
                    raise ValueError
                image = photo(path) if path.suffix.lower() in PHOTOS else None
                if image is None:
                    duration, aspect = self._video(path)
                    bucket, thumb = int(duration), None
                else:
                    duration, aspect, thumb = 0, image.width() / image.height(), pixels(image, 8)
                    bucket = sum(thumb) // (8 * len(thumb))
                if stamp(path) != original:
                    raise ValueError
                # Shortlist by video duration or mean photo color, then verify the content.
                detail = None
                candidates = (item for n in (bucket, bucket - 1, bucket + 1) for item in buckets.get((bool(duration), n), ()))
                for seconds, ratio, sample, group in candidates:
                    if self.cancel.is_set():
                        break
                    if abs(seconds - duration) > .05 or abs(aspect / ratio - 1) > .01:
                        continue
                    first, saved = group[0]
                    if stamp(first) != saved:
                        continue
                    if duration:
                        offsets = (0, .5, .15, .85) if duration >= 30 else (0,)
                        times = (round(min(seconds, duration)) * f for f in offsets)
                        if not all(similar(frame(first, t), frame(path, t), 4) for t in times):
                            continue
                        same = duration >= 30 and stream(first, seconds) == stream(path, duration)
                        if not same:
                            same = self._same_video(first, path, duration)
                    else:
                        if not similar(thumb, sample, 4):
                            continue
                        detail = detail or pixels(image, 192)
                        same = same_photo(reference(first), detail)
                    if same:
                        group.append((path, original))
                        break
                else:
                    buckets.setdefault((bool(duration), bucket), []).append((duration, aspect, thumb, [(path, original)]))
                checked += 1
            except (OSError, ValueError):
                failed += 1

        groups = []
        if not self.cancel.is_set():
            for (video, _), items in buckets.items():
                for _, _, _, group in items:
                    if len(group) < 2:
                        continue
                    files = []
                    for path, original in group:
                        try:
                            if stamp(path) != original:
                                continue
                        except OSError:
                            continue
                        files.append(dict(id=len(self.matches), path=str(path.relative_to(self.root)), size=original[2]))
                        self.matches.append((path, original))
                    if len(files) > 1:
                        groups.append(dict(video=video, files=files))
        return dict(groups=groups, checked=checked, failed=failed, cancelled=self.cancel.is_set())
