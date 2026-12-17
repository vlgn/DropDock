"""Compare local images and videos and move selected copies to the system trash."""
import base64
import json
import math
import os
import secrets
import subprocess
import threading
import time
from fractions import Fraction
from functools import cache, lru_cache
from pathlib import Path

from PySide6.QtCore import QBuffer, QFile, QIODevice, QSize, Qt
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


def photo(path, limit=512):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    if reader.supportsAnimation() and reader.imageCount() != 1:
        return None, None
    size = reader.size()
    if not size.isValid() or size.isEmpty():
        raise ValueError
    if max(size.width(), size.height()) > limit:
        reader.setScaledSize(size.scaled(QSize(limit, limit), Qt.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError
    if (image.width() > image.height()) != (size.width() > size.height()):
        size.transpose()
    return image, dict(width=size.width(), height=size.height())


def quality(file):
    area = file["width"] * file["height"]
    if "fps" in file:
        return area, file["audio"], file["fps"], file["bitrate"], file["size"]
    lossless = Path(file["path"]).suffix.lower() in {".png", ".bmp", ".tif", ".tiff"}
    return area, lossless, file["size"]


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
        self.groups = []
        self.token = None
        self.comparison = None

    def stop(self):
        self.cancel.set()
        proc = self.comparison
        if proc and proc.poll() is None:
            proc.kill()

    def folder(self, index):
        if type(index) is int and 0 <= index < len(self.matches):
            path, original, _ = self.matches[index]
            try:
                if path.resolve(strict=True) == path and stamp(path) == original:
                    return path.parent
            except OSError:
                pass
        return None

    def preview(self, token, index, large):
        if not token or token != self.token or self.cancel.is_set() or not self.folder(index):
            return None
        path, _, duration = self.matches[index]
        limit = 1920 if large else 480
        fmt = "jpeg"
        try:
            if duration:
                # Seek before opening the input so a long clip only needs one short decode.
                scale = f"scale='min(iw,{limit})':'min(ih,{limit})':force_original_aspect_ratio=decrease:force_divisible_by=2"
                for position in (duration / 2, 0):
                    data = self._read([FFMPEG, "-v", "error", "-threads", "2", "-protocol_whitelist", "file",
                                       "-ss", str(position), "-i", path, "-map", "0:V:0", "-frames:v", "1",
                                       "-vf", scale, "-threads", "1", "-c:v", "mjpeg", "-q:v", "2",
                                       "-f", "image2pipe", "-"], 15)
                    if data:
                        break
            else:
                image, _ = photo(path, limit)
                if image is None:
                    return None
                fmt = "png" if image.hasAlphaChannel() else "jpeg"
                buffer = QBuffer()
                buffer.open(QIODevice.WriteOnly)
                if not image.save(buffer, fmt, 94 if large else 86):
                    return None
                data = buffer.data()
            if data and token == self.token and not self.cancel.is_set() and self.folder(index):
                return f"data:image/{fmt};base64," + base64.b64encode(data).decode("ascii")
        except (OSError, ValueError):
            pass
        return None

    def trash(self, ids, progress=None):
        # Only accept IDs from this scan. Validate every group before touching any file.
        if (not self.token or not isinstance(ids, list) or not ids or
                any(type(i) is not int for i in ids) or len(set(ids)) != len(ids)):
            raise ValueError
        selected = set(ids)
        plan = []
        for group in self.groups:
            keep = next((i for i in group if i not in selected), None)
            if keep is None:
                raise ValueError
            plan.extend((keep, i) for i in group if i in selected)
        if len(plan) != len(ids):
            raise ValueError

        self.token = None
        moved = failed = skipped = size = last = 0
        for index, (keep, target) in enumerate(plan):
            if self.cancel.is_set():
                break
            if progress and time.monotonic() - last >= .15:
                last = time.monotonic()
                progress(index, len(plan))
            if not self.folder(keep) or not self.folder(target):
                skipped += 1
                continue
            path, original, _ = self.matches[target]
            try:
                if QFile.moveToTrash(str(path)):
                    size += original[2]
                    moved += 1
                else:
                    failed += 1
            except OSError:
                failed += 1
        return dict(moved=moved, size=size, failed=failed, skipped=skipped,
                    cancelled=moved + failed + skipped < len(plan))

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
                           "-show_entries", "stream=codec_type,width,height,duration,avg_frame_rate,bit_rate:"
                           "stream_disposition=attached_pic:format=duration,bit_rate",
                           "-of", "json", path], 15)
        info = json.loads(data)
        streams = info.get("streams", [])
        stream = next((s for s in streams if s.get("codec_type") == "video"
                       and not s.get("disposition", {}).get("attached_pic")), {})
        if not stream.get("height") or not stream.get("width"):
            raise ValueError
        container = info.get("format", {})
        seconds = float(stream.get("duration") or container.get("duration") or 0)
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError
        try:
            fps = round(float(Fraction(stream.get("avg_frame_rate", "0"))), 2)
        except (ValueError, ZeroDivisionError):
            fps = 0
        return seconds, dict(width=stream["width"], height=stream["height"], fps=fps, duration=seconds,
                             audio=any(s.get("codec_type") == "audio" for s in streams),
                             bitrate=int(stream.get("bit_rate") or container.get("bit_rate") or 0))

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
        self.groups.clear()
        self.token = None
        checked = failed = 0
        entries, inodes = [], set()

        def inaccessible(_):
            nonlocal failed
            failed += 1

        # A copy already in the recycle bin must never be the one we rely on keeping.
        trash = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash"
        for directory, dirs, names in self.root.walk(on_error=inaccessible):
            if self.cancel.is_set():
                break
            if (directory.is_relative_to(trash)
                    or any(p.lower() in {".trash", ".trashes", "$recycle.bin"} or p.startswith(".Trash-")
                           for p in directory.parts)):
                dirs.clear()
                continue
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
            return pixels(photo(path)[0], 192)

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
                image, meta = photo(path) if path.suffix.lower() in PHOTOS else (None, None)
                if image is None:
                    duration, meta = self._video(path)
                    aspect = meta["width"] / meta["height"]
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
                    first, saved, _ = group[0]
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
                        group.append((path, original, meta))
                        break
                else:
                    buckets.setdefault((bool(duration), bucket), []).append((duration, aspect, thumb, [(path, original, meta)]))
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
                    for path, original, meta in group:
                        try:
                            if stamp(path) != original:
                                continue
                        except OSError:
                            continue
                        files.append(dict(id=len(self.matches), path=str(path.relative_to(self.root)),
                                          size=original[2], **meta))
                        self.matches.append((path, original, meta.get("duration")))
                    if len(files) > 1:
                        files.sort(key=quality, reverse=True)
                        self.groups.append([f["id"] for f in files])
                        groups.append(dict(video=video, files=files))
        if groups:
            self.token = secrets.token_hex(12)
        return dict(groups=groups, token=self.token, checked=checked, failed=failed, cancelled=self.cancel.is_set())
