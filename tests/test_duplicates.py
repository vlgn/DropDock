import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage, QPainter

from duplicates import DuplicateScan, FFMPEG


def picture(path, *, edit=False, width=640):
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor("#51637a"))
    with QPainter(image) as painter:
        for i in range(10):
            painter.fillRect(i * 42, i * 18, 60, 75, QColor(22*i, 165, 100))
        if edit:
            painter.fillRect(405, 380, 15, 15, QColor("white"))
    image = image.scaledToWidth(width)
    image.setText("Description", path.name)
    assert image.save(str(path), quality=93)


class DuplicateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.album = self.root / "Видео и фото"
        self.album.mkdir()

    def test_visual_match_and_exclusions(self):
        picture(self.root / "one.png")
        picture(self.album / "renamed.png")
        picture(self.album / "small.jpg", width=320)
        picture(self.root / "changed.png", edit=True)
        (self.album / "broken.jpg").write_bytes(b"unfinished")
        shutil.copy(self.root / "one.png", self.root / "incomplete.png.part")
        (self.root / "audio.mp3").touch()
        if os.name == "posix":
            (self.root / "symlink.png").symlink_to(self.root / "one.png")
            os.link(self.root / "one.png", self.root / "copy-link.png")
        scan = DuplicateScan(self.root)
        results = scan.run()
        self.assertEqual(results["failed"], 1)
        self.assertEqual(results["checked"], 4)
        self.assertEqual(len(results["groups"]), 1)
        files = results["groups"][0]["files"]
        self.assertEqual(len(files), 3)
        self.assertTrue({"renamed.png", "small.jpg"} <= {Path(f["path"]).name for f in files})
        self.assertTrue(all(f["size"] > 0 for f in files))
        self.assertEqual(scan.folder(files[0]["id"]), (self.root / files[0]["path"]).parent)
        self.assertIsNone(scan.folder(-1))
        self.assertIsNone(scan.folder("../../other"))
        (self.root / files[0]["path"]).write_bytes(b"changed")
        self.assertIsNone(scan.folder(files[0]["id"]))

    def test_cancel_no_partial_results_or_edits(self):
        for i in range(3):
            picture(self.root / f"{i}.png")
        before = {p: p.read_bytes() for p in self.root.glob("*.png")}
        scan = DuplicateScan(self.root)
        result = scan.run(lambda *_: scan.cancel.set())
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["groups"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    @unittest.skipUnless(shutil.which(str(FFMPEG)), "needs FFmpeg")
    def test_long_video_shortlist_and_remux(self):
        source = self.root / "two-hours.mp4"
        def make(path, seconds, vf):
            subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"color=blue:s=128x72:d={seconds}:r=1",
                            "-vf", vf, "-c:v", "libx264", "-g", "20", str(path)], check=True)
        make(source, 7200, "null")
        make(self.root / "one-hour.mp4", 3600, "null")
        make(self.root / "different.mp4", 7200, "negate=enable='between(t,3500,3700)'")
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-c", "copy", "-metadata", "title=Another",
                        str(self.album / "remux.mkv")], check=True)
        scan = DuplicateScan(self.root)
        with patch.object(scan, "_same_video", wraps=scan._same_video) as full:
            result = scan.run()
            self.assertEqual(full.call_count, 0)
        self.assertEqual((result["checked"], result["failed"]), (4, 0))
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual({Path(f["path"]).name for f in result["groups"][0]["files"]}, {"two-hours.mp4", "remux.mkv"})

    @unittest.skipUnless(shutil.which(str(FFMPEG)), "needs FFmpeg")
    def test_video_resize_and_audio(self):
        source = self.root / "source.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:duration=1:rate=25",
                        "-c:v", "libx264", "-crf", "15", str(source)], check=True)
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-f", "lavfi", "-i", "sine=duration=1",
                        "-vf", "scale=640:360", "-crf", "18", str(self.root / "smaller.mp4")], check=True)
        result = DuplicateScan(self.root).run()
        self.assertEqual(len(result["groups"]), 1)

    @unittest.skipUnless(shutil.which(str(FFMPEG)), "needs FFmpeg")
    def test_whole_video_not_just_cover(self):
        def make(name, vf, title):
            subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240:duration=2:rate=12",
                            "-vf", vf, "-metadata", "title=" + title, "-c:v", "libx264", "-crf", "14",
                            str(self.album / name)], check=True)
        make("first.mp4", "null", "first")
        make("second.mkv", "null", "second")
        make("cut.mp4", "drawbox=x=0:y=0:w=220:h=200:color=red:t=fill:enable=eq(n\\,12)", "cut")
        result = DuplicateScan(self.root).run()
        self.assertEqual((result["checked"], result["failed"]), (3, 0))
        self.assertEqual(len(result["groups"]), 1)
        self.assertTrue(result["groups"][0]["video"])
        self.assertEqual({Path(f["path"]).name for f in result["groups"][0]["files"]}, {"first.mp4", "second.mkv"})
