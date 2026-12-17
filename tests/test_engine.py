import asyncio
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from cyberdrop_dl import appdata
from cyberdrop_dl.crawlers import bunkr, redgifs
from cyberdrop_dl.exceptions import ScrapeError
from cyberdrop_dl.network.downloads import DownloadClient
from cyberdrop_dl.scrape_mapper import _best_match, get_crawlers_mapping

from downloads import ENGINE
from sorter import SortPlan
import engine


class SitesTest(unittest.TestCase):
    def test_original_domains_have_handlers(self):
        mapping = get_crawlers_mapping()
        domains = """bunkr.cr bunkrr.su celebforum.to coomer.su cyberdrop.me cyberfile.me
        e-hentai.org erome.com fapello.com f95zone.to gofile.io hotpic.cc ibb.co imageban.ru
        imgbox.com imgur.com img.kiwi jpg.church jpg.homes jpg.fish jpg.fishing jpg.pet jpeg.pet
        jpg1.su jpg2.su jpg3.su jpg4.su host.church kemono.su leakedmodels.com mediafire.com
        nudostar.com nudostar.tv omegascans.org pimpandhost.com pixeldrain.com postimg.cc
        realbooru.com reddit.com i.redd.it v.redd.it redgifs.com rule34.xxx rule34.xyz rule34vault.com
        saint2.su scrolller.com simpcity.su forums.socialmediagirls.com toonily.com xbunker.cc xbunkr.com"""
        for host in domains.split():
            with self.subTest(host=host):
                self.assertIsNotNone(_best_match(mapping, host))
        self.assertIn("redgifs.com", engine.catalog()["RedGIFs"])


class TestHost(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        data = b"\x89PNG\r\n\x1a\n" + bytes(2048)
        if self.path.startswith("/missing"):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Last-Modified", "Tue, 06 Jan 2026 10:11:12 GMT")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), TestHost)
        cls.server.requests = []
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.folder = self.work / "Загрузки"
        self.history = self.work / "files.sqlite3"
        self.server.requests.clear()

    def load(self, path, kind="all"):
        job = dict(url=self.base + path, kind=kind, folder=str(self.folder), history=str(self.history))
        with tempfile.TemporaryDirectory(dir=self.work) as run:
            response = subprocess.run(ENGINE, cwd=run, timeout=22, capture_output=True, text=True,
                                      env={**os.environ, "CDL_APPDATA_FOLDER": run},
                                      input=json.dumps(job))
        self.assertEqual(response.returncode, 0, response.stderr[-1500:])
        return json.loads(response.stdout.splitlines()[-1])

    def test_download(self):
        result = self.load("/sample.png")
        self.assertEqual(result["status"], "done", result)
        file = Path(result["directory"]) / result["filename"]
        self.assertEqual(file.stat().st_size, result["size"])
        if os.name == "posix":
            self.assertEqual(file.stat().st_mode & 0o077, 0)

    def test_bunkr_size_and_filter(self):
        from bs4 import BeautifulSoup
        from yarl import URL

        sizes = [("test.png", 2056), ("skip.mp4", 10000)]
        lookups = []
        unavailable = {2}

        async def album(_, url):
            entries = [dict(id=i, name=name, original=None, extension="image", type="file",
                            slug=f"item{i}", size=size, timestamp="14:05:00 01/01/2026",
                            thumbnail="https://example.org/thumb.png")
                       for i, (name, size) in enumerate(sizes)]
            return BeautifulSoup('<meta property="og:title" content="Example"><script>window.albumFiles = '
                                 + json.dumps(entries) + ';</script>', 'html.parser')

        async def lookup(_, file_id):
            lookups.append(file_id)
            if file_id in unavailable:
                raise ScrapeError(404)
            return bunkr.FileDownload(src=URL(self.base + ("/test.png" if file_id == 0 else "/skip.mp4")))

        async def sign(_, src):
            return src

        def fetch(run):
            with (
                patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work / run)),
                patch.object(bunkr.BunkrCrawler, "_request_soup_lenient", album),
                patch.object(bunkr.BunkrAPI, "download", lookup),
                patch.object(bunkr.BunkrAPI, "sign", sign),
            ):
                return engine.run(dict(url="https://bunkr.cr/a/example", kind="images", folder=str(self.folder),
                                       history=str(self.history)))

        with patch.object(engine, "emit") as emit:
            result = fetch("first")
        self.assertEqual(result["status"], "done", result)
        self.assertEqual(result["size"], 2056)
        self.assertEqual(result["title"], "Example")
        self.assertEqual((result["skipped"], result["failed"]), (1, 0))
        events = [c.args[0] for c in emit.call_args_list if c.args[0].get("total")]
        self.assertTrue(events)
        self.assertTrue(all(e["total"] == 1 and e["total_bytes"] == 2056 for e in events), events[:2])
        plan = SortPlan(self.folder, False)
        plan.scan()
        plan.move(history_path=self.history)
        self.server.requests.clear()
        lookups.clear()
        unavailable.add(0)
        self.assertEqual(fetch("again")["status"], "existing")
        self.assertNotIn(0, lookups)
        self.assertEqual(self.server.requests, [])
        sizes.append(("missing.png", 1024))
        missing = fetch("no-link")
        self.assertEqual((missing["status"], missing["existing"], missing["failed"], missing["link_errors"]),
                         ("partial", 1, 1, 0))
        sizes.pop()
        unavailable.remove(0)
        sizes[0] = ("test.png", 3000)
        self.assertEqual(fetch("size-changed")["status"], "done")
        self.assertEqual(len(self.server.requests), 1)

    def test_bunkr_preparation_while_first_file_waits(self):
        from bs4 import BeautifulSoup
        from yarl import URL

        entries = [dict(id=i, name=f"{i}.png", original=None, extension="image", type="file",
                        slug=f"item{i}", size=2056, timestamp="14:05:00 01/01/2026",
                        thumbnail="https://example.org/thumb.png") for i in range(2)]
        first_request = asyncio.Event()
        snapshots = []

        async def album(_, url):
            return BeautifulSoup('<meta property="og:title" content="Example"><script>window.albumFiles = '
                                 + json.dumps(entries) + ';</script>', 'html.parser')

        async def lookup(_, file_id):
            if file_id == 1:
                await asyncio.wait_for(first_request.wait(), 5)
            return bunkr.FileDownload(src=URL(self.base + f"/{file_id}.png"))

        async def report(progress, mapper):
            while not progress.pending:
                await asyncio.sleep(.01)
            snapshots.append(progress.snapshot(mapper))
            progress.changed_at -= 8
            snapshots.append(progress.snapshot(mapper))
            first_request.set()

        async def sign(_, src):
            await asyncio.wait_for(first_request.wait(), 5)
            return src

        with (
            patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work)),
            patch.object(bunkr.BunkrCrawler, "_request_soup_lenient", album),
            patch.object(bunkr.BunkrAPI, "download", lookup),
            patch.object(bunkr.BunkrAPI, "sign", sign),
            patch.object(engine.Transfer, "report", report),
        ):
            result = engine.run(dict(url="https://bunkr.cr/a/example", kind="all", folder=str(self.folder)))
        self.assertEqual(result["count"], 2, result)
        preparing, waiting = snapshots
        self.assertEqual(preparing["phase"], "preparing")
        self.assertEqual((preparing["prepared"], preparing["total"], preparing["count"]), (1, 2, 0))
        self.assertEqual((preparing["current"], preparing["idle"]), ("", 0))
        self.assertEqual(waiting["phase"], "request")
        self.assertGreaterEqual(waiting["idle"], 8)

    def test_not_a_success(self):
        for path, kind in [("/unsupported", "all"), ("/image.png", "videos"), ("/missing.png", "images")]:
            with self.subTest(path=path):
                result = self.load(path, kind)
                self.assertEqual(result["status"], "error", result)
                self.assertTrue(result["message"])
        self.assertFalse(list(self.folder.rglob("*.png")))

    def load_profile(self, names, run):
        async def profile(_, url, **kwargs):
            if url.path.endswith("/auth/temporary"):
                return {"token": "test"}
            gifs = [{"id": name, "createDate": 1670000000, "urls": {"hd": self.base + "/" + name + ".png",
                     "sd": self.base + "/sd.png"}} for name in names]
            return {"gifs": gifs if url.query["page"] == "1" else []}

        with patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work / run)), \
                patch.object(redgifs.RedGifsCrawler, "request_json", profile):
            return engine.run(dict(url="https://www.redgifs.com/users/example", kind="images",
                                   folder=str(self.folder), history=str(self.history)))

    def test_partial_album_and_retry(self):
        names = ["first", "missing1", "missing2", "last"]

        first = self.load_profile(names, "first")
        self.assertEqual((first["status"], first["count"]), ("partial", 2), first)
        self.assertEqual(first["failed"], 2)
        self.assertEqual(first["message"], "Файл или страница не найдены.")
        self.assertCountEqual(self.server.requests, ["/" + name + ".png" for name in names])
        self.server.requests.clear()
        retry = self.load_profile(names, "retry")
        self.assertCountEqual(self.server.requests, ["/missing1.png", "/missing2.png"])
        self.assertEqual((retry["status"], retry["count"], retry["existing"], retry["failed"]),
                         ("partial", 0, 2, 2))
        self.assertEqual(retry["size"], 0)

    def test_download_timeout_retries_only_once(self):
        attempts = []
        download = DownloadClient.download_file

        async def intermittent(client, domain, item):
            attempts.append(item.attempts)
            if item.attempts == 1 or item.url.path == "/offline.png":
                raise TimeoutError
            return await download(client, domain, item)

        with patch.object(DownloadClient, "download_file", intermittent):
            for name, status in [("flaky", "done"), ("offline", "error")]:
                with patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work / name)):
                    outcome = engine.run(dict(url=self.base + "/" + name + ".png", kind="all", folder=str(self.folder)))
                self.assertEqual(outcome["status"], status, outcome)
                self.assertEqual(attempts, [1, 2])
                attempts.clear()
        self.assertEqual(outcome["failed"], 1)
        self.assertIn("сайт", outcome["message"].lower())

    def test_page_failure_is_not_a_file_count(self):
        async def missing(_, url):
            raise ScrapeError(404)

        with patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work)), \
                patch.object(bunkr.BunkrCrawler, "_request_soup_lenient", missing):
            outcome = engine.run(dict(url="https://bunkr.cr/a/example", kind="all", folder=str(self.folder)))
        self.assertEqual((outcome["status"], outcome["failed"], outcome["link_errors"]), ("error", 0, 1))

    def test_redgifs_profile(self):
        async def fake_json(_, url, **kwargs):
            if url.path.endswith("/auth/temporary"):
                return {"token": "test"}
            self.assertEqual(url.path, "/v2/users/example/search")
            gifs = [{"id": name, "createDate": 1670000000,
                     "urls": {"hd": self.base + "/" + name + ".png", "sd": self.base + "/sd.png"}}
                    for name in ("first", "second", "first")]
            return {"gifs": gifs if url.query["page"] == "1" else []}

        with patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work)), \
                patch.object(redgifs.RedGifsCrawler, "request_json", fake_json):
            result = engine.run(dict(url="https://www.redgifs.com/users/example", kind="images",
                                     folder=str(self.folder)))
        self.assertEqual(result["status"], "done", result)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["title"], "example")
        self.assertEqual(sorted(p.name for p in self.folder.rglob("*.png")), ["first.png", "second.png"])


    def test_existing_file_is_distinct_from_new_download(self):
        self.assertEqual(self.load("/again.png")["status"], "done")
        self.assertEqual(self.load("/again.png")["status"], "existing")
        self.assertEqual(len(list(self.folder.rglob("*.png"))), 1)
        self.assertEqual(self.server.requests, ["/again.png"])

    def test_existing_files_are_progress_even_without_new_bytes(self):
        progress = engine.Transfer("all")
        progress.sizes = {n: 1024 for n in range(898)}
        progress.has_album = True
        progress.pending[897] = Mock(filename="next.png", size=1024, attempts=1)
        mapper = Mock()
        mapper.tui.files.stats = Mock(completed=13, failed=0, skipped=0)
        mapper.tui.scrape_errors = []
        mapper.tui.downloads.__json__ = lambda: []
        mapper.tui.downloads.bytes_downloaded = 13 * 1024
        mapper.tui.status.__json__ = lambda: {"messages": []}
        progress.snapshot(mapper)
        progress.changed_at -= 316
        for key in range(122):
            progress.sizes.pop(key)
            progress.existing.append(self.folder / f"{key}.png")
        event = progress.snapshot(mapper)
        self.assertEqual((event["total"], event["count"]), (898, 13))
        self.assertEqual((event["existing"], event["percent"]), (122, 15))
        self.assertEqual(event["total_bytes"], 776 * 1024)
        self.assertEqual((event["phase"], event["idle"]), ("checking", 0))
        progress.changed_at -= 8
        waiting = progress.snapshot(mapper)
        self.assertEqual(waiting["phase"], "request")
        self.assertGreaterEqual(waiting["idle"], 8)

    def test_repeat_after_sort_and_delete(self):
        url = "/a/lake.png?source=sensitive"
        self.assertEqual(self.load(url)["status"], "done")
        photos = self.folder / "Фото"
        photos.mkdir()
        (photos / "lake.png").write_bytes(b"other")
        plan = SortPlan(self.folder, False)
        plan.scan()
        self.assertEqual(plan.move(history_path=self.history)["renamed"], 1)
        moved = photos / "lake (1).png"
        self.assertTrue(moved.is_file())
        self.assertEqual(self.load(url)["status"], "existing")
        self.assertEqual(len(self.server.requests), 1)
        self.assertFalse((self.folder / "lake.png").exists())
        self.assertNotIn(b"sensitive", self.history.read_bytes())
        moved.unlink()
        self.assertEqual(self.load(url)["status"], "done")
        self.assertEqual(len(self.server.requests), 2)
        self.assertEqual((photos / "lake.png").read_bytes(), b"other")
        self.folder = self.work / "Другой каталог"
        self.assertEqual(self.load(url)["status"], "done")
        self.assertEqual(len(self.server.requests), 3)

    def test_changed_files_and_distinct_sources(self):
        self.assertEqual(self.load("/one/image.png")["status"], "done")
        source = self.folder / "image.png"
        source.write_bytes(b"X" * source.stat().st_size)
        self.assertEqual(self.load("/one/image.png")["status"], "done")
        self.assertEqual(self.load("/two/image.png")["status"], "done")
        self.assertEqual(source.read_bytes(), b"X" * 2056)
        self.assertEqual(len(list(self.folder.glob("*.png"))), 3)
        self.assertEqual(self.load("/one/image.png")["status"], "existing")
        self.assertEqual(self.load("/two/image.png")["status"], "existing")
        self.assertEqual(len(self.server.requests), 3)

    def test_changed_album_only_downloads_new_files(self):
        names = ["first", "second"]

        self.assertEqual(self.load_profile(names, "initial")["count"], 2)
        plan = SortPlan(self.folder, False)
        plan.scan()
        self.assertEqual(plan.move(history_path=self.history)["failed"], 0)
        names.append("new")
        self.server.requests.clear()
        update = self.load_profile(names, "updated")
        self.assertEqual(update["status"], "done", update)
        self.assertEqual(update["count"], 1)
        self.assertEqual(update["existing"], 2)
        self.assertEqual(self.server.requests, ["/new.png"])
        self.assertEqual(len(list(self.folder.rglob("*.png"))), 3)
        # A file saved before DropDock kept its own history is recognized by the downloader.
        new = next(self.folder.rglob("new.png"))
        new.with_name("old.png").write_bytes(new.read_bytes())
        names.extend(["old", "latest"])
        mixed = self.load_profile(names, "legacy")
        self.assertEqual((mixed["count"], mixed["existing"]), (1, 4))
        self.assertEqual(len(list(self.folder.rglob("*.png"))), 5)

    def test_legacy_pages(self):
        from bs4 import BeautifulSoup
        import legacy

        async def html(_, url, **kwargs):
            if url.path.startswith("/a/") and url.host == "imageban.ru":
                doc = '<title>Album</title><div class="row text-center"><a href="/show/test">file</a></div>'
            elif url.host == "imageban.ru":
                doc = f'<img id="img_main" src="{self.base}/imageban.png">'
            elif url.host == "img.kiwi":
                doc = (f'<meta property="og:image" content="{self.base}/kiwi.png">'
                       '<p class="description-meta">Uploaded <span title="2024-01-03T02:10:01Z"></span></p>')
            else:
                doc = f'<h1 id="title">Album</h1><a class="image" href="{self.base}/xbunkr.png"></a>'
            return BeautifulSoup(doc, "html.parser")

        async def api(_, url, **kwargs):
            return {"post": {"id": "1", "user": "2", "service": "album", "user_name": "sample",
                             "title": "Sample", "file": {"name": "photo.png", "path": "/" + "0"*64 + ".png",
                                                          "server": self.base}}}

        for site, path in (("imageban.ru","a/test"), ("img.kiwi","image/test"), ("xbunkr.com","a/test"),
                           ("coomer.su","album/user/2/post/1"), ("kemono.su","album/user/2/post/1")):
            with (
                self.subTest(site=site),
                patch.object(appdata, "_default_app_dirs", appdata.AppDirs.from_path(self.work/site)),
                patch.object(legacy.Crawler, "request_soup", html),
                patch.object(legacy.KemonoAPI, "request_json", api),
            ):
                result = engine.run(dict(url=f"https://{site}/{path}", kind="images",
                                         folder=str(self.folder/site)))
                self.assertEqual(result["status"], "done", result)
                self.assertEqual(result["count"], 1)

    def test_existing_partial_is_not_overwritten(self):
        self.folder.mkdir()
        foreign = self.folder / "sample.png.part"
        foreign.write_bytes(b"unfinished elsewhere")
        result = self.load("/sample.png")
        self.assertEqual(result["status"], "done")
        self.assertEqual(foreign.read_bytes(), b"unfinished elsewhere")
        self.assertEqual((self.folder / result["filename"]).stat().st_size, 2056)
