import base64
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

    def test_previews_only_for_unchanged_matches(self):
        picture(self.root / "one.png", width=1280)
        picture(self.album / "two.png", width=1280)
        scan = DuplicateScan(self.root)
        result = scan.run()
        token = result["token"]
        first = result["groups"][0]["files"][0]
        for large, width in [(False, 480), (True, 1280)]:
            data = scan.preview(token, first["id"], large)
            image = QImage.fromData(base64.b64decode(data.split(",")[1]))
            self.assertEqual((image.width(), image.height()), (width, width * 3 // 4))
        for invalid in (-1, True, 2, "one.png"):
            self.assertIsNone(scan.preview(token, invalid, False))
        self.assertIsNone(scan.preview("old", first["id"], False))
        (self.root / first["path"]).write_bytes(b"changed")
        self.assertIsNone(scan.preview(token, first["id"], True))
        scan.stop()
        self.assertIsNone(scan.preview(token, result["groups"][0]["files"][1]["id"], False))

    def test_best_photo_and_batch(self):
        for edit in (False, True):
            folder = self.album if edit else self.root
            picture(folder / "a.jpg", width=320, edit=edit)
            picture(folder / "b.png", width=1280, edit=edit)
            picture(folder / "c.jpg", width=1280, edit=edit)
        scan = DuplicateScan(self.root)
        groups = scan.run()["groups"]
        self.assertEqual(len(groups), 2)
        for group in groups:
            best = group["files"][0]
            self.assertEqual(Path(best["path"]).name, "b.png")
            self.assertEqual((best["width"], best["height"]), (1280, 960))
        ids = [f["id"] for g in groups for f in g["files"][1:]]
        with patch("duplicates.QFile") as qt:
            qt.moveToTrash.return_value = True
            result = scan.trash(ids)
            self.assertEqual(result["moved"], 4)
            self.assertEqual(result["failed"], 0)
            self.assertEqual({Path(c.args[0]) for c in qt.moveToTrash.call_args_list},
                             set(self.root.rglob("*.jpg")))

    def test_trash_rejects_bad_selection_and_changed_files(self):
        for name in ("one", "two", "three"):
            picture(self.root / (name + ".png"))
        scan = DuplicateScan(self.root)
        files = scan.run()["groups"][0]["files"]
        a, b, c = [f["id"] for f in files]
        with patch("duplicates.QFile") as qt:
            for invalid in ([], [a,b,c], [a,a], [True], [-1], [c+1], ["file.png"], None):
                with self.assertRaises(ValueError):
                    scan.trash(invalid)
            (self.root / files[0]["path"]).write_bytes(b"edited")
            result = scan.trash([b, c])
            self.assertEqual(result["skipped"], 2)
            qt.moveToTrash.assert_not_called()
        scan = DuplicateScan(self.root)
        files = scan.run()["groups"][0]["files"]
        (self.root / files[1]["path"]).write_bytes(b"edited")
        with patch("duplicates.QFile") as qt:
            self.assertEqual(scan.trash([files[1]["id"]])["skipped"], 1)
            qt.moveToTrash.assert_not_called()

    def test_trash_cannot_be_a_keeper(self):
        picture(self.root / "only.png")
        for name in (".Trash-123/files", ".Trashes", "$RECYCLE.BIN", "data/Trash/files"):
            directory = self.root / name
            directory.mkdir(parents=True)
            picture(directory / "copy.png", width=1280)
        with patch.dict(os.environ, XDG_DATA_HOME=str(self.root / "data")):
            result = DuplicateScan(self.root).run()
            self.assertEqual(result["checked"], 1)
            self.assertFalse(result["groups"])

    def test_trash_failure_stop_and_keeper_recheck(self):
        for i in range(4):
            picture(self.root / f"{i}.png")
        scan = DuplicateScan(self.root)
        files = scan.run()["groups"][0]["files"]
        ids = [f["id"] for f in files[1:]]
        with patch("duplicates.QFile") as qt:
            qt.moveToTrash.side_effect = lambda _: scan.stop() or False
            result = scan.trash(ids)
            self.assertTrue(result["cancelled"])
            self.assertEqual((result["moved"], result["failed"]), (0, 1))
            self.assertEqual(qt.moveToTrash.call_count, 1)
            self.assertEqual(len(list(self.root.glob("*.png"))), 4)
        scan = DuplicateScan(self.root)
        files = scan.run()["groups"][0]["files"]
        with patch("duplicates.QFile") as qt:
            qt.moveToTrash.side_effect = lambda _: (self.root / files[0]["path"]).rename(self.root / "other.png") or True
            result = scan.trash(ids)
            self.assertEqual((result["moved"], result["skipped"]), (1, 2))
            self.assertEqual(qt.moveToTrash.call_count, 1)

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
        self.assertTrue(all(f["bitrate"] > 0 for f in result["groups"][0]["files"]))
        for file in result["groups"][0]["files"]:
            self.assertEqual(file["duration"], 7200)
            data = scan.preview(result["token"], file["id"], False)
            image = QImage.fromData(base64.b64decode(data.split(",")[1]))
            self.assertFalse(image.isNull())
            self.assertGreater(image.pixelColor(4, 4).blue(), 230)

    @unittest.skipUnless(shutil.which(str(FFMPEG)), "needs FFmpeg")
    def test_video_resize_and_audio(self):
        source = self.root / "source.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:duration=1:rate=25",
                        "-c:v", "libx264", "-crf", "15", str(source)], check=True)
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-f", "lavfi", "-i", "sine=duration=1",
                        "-vf", "scale=640:360", "-crf", "18", str(self.root / "smaller.mp4")], check=True)
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-f", "lavfi", "-i", "sine=duration=1",
                        "-c:v", "copy", str(self.root / "sound.mp4")], check=True)
        result = DuplicateScan(self.root).run()
        self.assertEqual(len(result["groups"]), 1)
        files = result["groups"][0]["files"]
        self.assertEqual([f["path"] for f in files], ["sound.mp4", "source.mp4", "smaller.mp4"])
        self.assertTrue(files[0]["audio"])
        self.assertFalse(files[1]["audio"])
        self.assertEqual(files[0]["fps"], 25)
        self.assertGreater(files[0]["bitrate"], 0)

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
