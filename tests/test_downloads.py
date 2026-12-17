import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from downloads import Queue, parse_links


class QueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = (self.root / "state.json", self.root, None, lambda state: None)
        self.queue = Queue(*self.args)

    def test_saved_theme_and_old_state(self):
        self.queue.path.write_text('{"jobs":[]}', encoding="utf-8")
        restored = Queue(*self.args)
        self.assertEqual(restored.state["theme"], "dark")
        restored.state["theme"] = "light"
        restored.save()
        self.assertEqual(Queue(*self.args).state["theme"], "light")

    def test_title_from_history(self):
        self.queue.jobs.append(dict(url="https://bunkr.cr/a/code", folder=str(self.root),
                                    directory=str(self.root / "Путешествие (bunkr)"), status="done"))
        self.queue.save()
        self.assertEqual(Queue(*self.args).jobs[0]["title"], "Путешествие")

    def test_batch(self):
        url = "https://www.redgifs.com/watch/AbCd"
        self.assertEqual(list(parse_links(f"{url}\n{url}  imgur.com/a/1")), [url, "https://imgur.com/a/1"])
        self.assertEqual(parse_links("redd.it/xyz"), {"https://www.reddit.com/comments/xyz": "https://redd.it/xyz"})

    @patch.object(Queue, "advance")
    def test_invalid_is_atomic(self, advance):
        for url in ("file:///etc/hosts", "https://", "ftp://files.com/x", "https://u:pw@test.net/a",
                    "https://site.test:bad", "javascript:alert(1)", "https://.invalid", "https://%23.test/a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.queue.add("https://imgur.com/a/1 " + url, "all")
        self.assertFalse(self.queue.jobs)
        advance.assert_not_called()
        with self.assertRaises(ValueError):
            self.queue.add("", "all")

    def test_stop_retry_history_and_clear(self):
        with patch.object(self.queue, "advance"):
            self.queue.add("example.org/a.png", "images")
            job = self.queue.jobs[0]
            key = job["id"]
            with self.assertRaises(ValueError):
                self.queue.add("example.org/a.png", "images")
            self.queue.action("stop", key)
            self.queue.finished(key, {"status": "done"})
            self.assertEqual(job["status"], "stopped")
            self.queue.action("retry", key)
            self.assertEqual(self.queue.find(key)["status"], "waiting")
            self.queue.action("clear", None)
            self.assertTrue(self.queue.jobs)
        self.queue.save()
        if os.name == "posix":
            self.assertEqual(os.stat(self.args[0]).st_mode & 0o777, 0o600)
        restored = Queue(*self.args)
        self.assertEqual(restored.find(key)["status"], "stopped")
        sample = self.root / "a.png"
        sample.write_bytes(b"file")
        restored.action("clear", None)
        self.assertEqual(restored.jobs, [])
        self.assertTrue(sample.exists())
