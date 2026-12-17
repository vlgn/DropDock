import errno
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sorter import SortPlan


class SortTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Входящие"
        self.root.mkdir()

    def file(self, name, data=b"test"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_recursive_preview_and_duplicates(self):
        originals = [self.file("А/лес.JPEG", b"one"), self.file("Б/лес.JPEG", b"two"),
                     self.file("День/Море/a.MOV"), self.file("image.heic")]
        other = [self.file(name) for name in ("notes.txt", "a.mp4.part", "b.mp3", "c.jpg.crdownload")]
        first = self.file("Фото/лес.JPEG", b"original")
        plan = SortPlan(self.root, False)
        with patch("sorter.probe", side_effect=AssertionError):
            preview = plan.scan()
        self.assertEqual(preview["counts"], {"Фото": 3, "Видео": 1})
        self.assertFalse((self.root / "Видео").exists())
        self.assertTrue(all(f.exists() for f in originals))
        self.file("Фото/лес (1).JPEG", b"new")
        result = plan.move()
        self.assertEqual(result["renamed"], 2)
        self.assertEqual(result["counts"], preview["counts"])
        self.assertTrue(all(not f.exists() for f in originals))
        self.assertTrue(all(f.exists() for f in other))
        self.assertEqual(first.read_bytes(), b"original")
        self.assertEqual({p.read_bytes() for p in first.parent.glob("*.JPEG")}, {b"one", b"two", b"original", b"new"})
        self.assertTrue((self.root / "Видео/a.MOV").is_file())
        self.assertEqual(sum(SortPlan(self.root, False).scan()["counts"].values()), 0)

    def test_durations(self):
        cases = {"short.mp4": 14.99, "a.mp4": 15, "b.mp4": 15.01, "c.mp4": 45, "d.mp4": 45.01, "broken.mkv": None}
        for name in cases:
            self.file("Видео/" + name)
        with patch("sorter.probe", side_effect=lambda path: cases[path.name]):
            plan = SortPlan(self.root, True)
            self.assertEqual(list(plan.scan()["counts"].values()), [0, 2, 2, 1, 1])
            plan.move()
            self.assertEqual(sum(SortPlan(self.root, True).scan()["counts"].values()), 0)
        for directory, names in [("До 15 с", ["short.mp4", "a.mp4"]), ("Свыше 15 до 45 с", ["b.mp4", "c.mp4"]),
                                 ("Дольше 45 с", ["d.mp4"]), ("Длительность неизвестна", ["broken.mkv"])]:
            self.assertCountEqual([p.name for p in (self.root / "Видео" / directory).iterdir()], names)
        together = SortPlan(self.root, False)
        self.assertEqual(together.scan()["counts"]["Видео"], len(cases))
        self.assertEqual(together.move()["failed"], 0)
        self.assertTrue(all((self.root / "Видео" / name).is_file() for name in cases))

    def test_actual_ffprobe(self):
        for seconds in (15, 16, 45, 46):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=blue:s=32x32:r=1:d={seconds}",
                            "-c:v", "mpeg4", str(self.root / f"{seconds}.mp4")], check=True)
        self.file("broken.mp4")
        self.file("script.ts", b"const foo = 123;")
        plan = SortPlan(self.root, True)
        self.assertEqual(list(plan.scan()["counts"].values()), [0, 1, 2, 1, 1])
        self.assertEqual(plan.move()["failed"], 0)

    def test_changed_files_and_cancel(self):
        source = self.file("old.jpg")
        plan = SortPlan(self.root, False)
        plan.scan()
        source.write_bytes(b"changed")
        self.assertEqual(plan.move()["failed"], 1)
        self.assertEqual(source.read_bytes(), b"changed")
        plan = SortPlan(self.root, False)
        plan.scan()
        plan.cancel.set()
        self.assertEqual(sum(plan.move()["counts"].values()), 0)
        self.assertTrue(source.exists())

    def test_move_between_drives(self):
        source = self.file("a.jpg", b"new")
        previous = self.file("Фото/a.jpg", b"previous")
        plan = SortPlan(self.root, False)
        plan.scan()
        with patch("sorter.os.link", side_effect=OSError(errno.EXDEV, "separate devices")):
            with patch("sorter.shutil.copyfileobj", side_effect=OSError(errno.ENOSPC, "full")):
                self.assertEqual(plan.move()["failed"], 1)
            self.assertEqual(list(previous.parent.iterdir()), [previous])
            self.assertEqual(source.read_bytes(), b"new")
            self.assertEqual(plan.move()["renamed"], 1)
        self.assertFalse(source.exists())
        self.assertEqual(previous.read_bytes(), b"previous")
        self.assertEqual((self.root / "Фото/a (1).jpg").read_bytes(), b"new")

    def test_cancel_after_first_file(self):
        self.file("a.jpg")
        self.file("b.jpg")
        plan = SortPlan(self.root, False)
        plan.scan()
        result = plan.move(lambda index, name: plan.cancel.set())
        self.assertEqual(result["counts"]["Фото"], 1)
        self.assertTrue((self.root / "Фото/a.jpg").exists())
        self.assertTrue((self.root / "b.jpg").exists())

    def test_windows_unsupported_link(self):
        self.file("a.jpg")
        plan = SortPlan(self.root, False)
        plan.scan()
        unsupported = OSError(errno.EINVAL, "function not supported")
        unsupported.winerror = 1
        with patch("sorter.os.link", side_effect=unsupported):
            self.assertEqual(plan.move()["counts"]["Фото"], 1)

    def test_links_and_destination_escape(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "test.jpg").write_bytes(b"external")
        (self.root / "shortcut.jpg").symlink_to(outside / "test.jpg")
        (self.root / "linked").symlink_to(outside, target_is_directory=True)
        source = self.file("src/file.png")
        plan = SortPlan(self.root, False)
        self.assertEqual(plan.scan()["counts"]["Фото"], 1)
        (self.root / "Фото").symlink_to(outside, target_is_directory=True)
        self.assertEqual(plan.move()["failed"], 1)
        self.assertTrue(source.exists())
        self.assertEqual(list(outside.iterdir()), [outside / "test.jpg"])

    def test_blocked_folder(self):
        original = self.file("Фото", b"occupied")
        source = self.file("test.webp")
        plan = SortPlan(self.root, False)
        plan.scan()
        self.assertEqual(plan.move()["failed"], 1)
        self.assertTrue(source.exists())
        self.assertEqual(original.read_bytes(), b"occupied")
