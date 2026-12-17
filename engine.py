"""One isolated Cyberdrop-DL run. Only structured progress leaves this process."""

import asyncio
import itertools
import json
import os
import sys
import time
from contextlib import closing, suppress
from pathlib import Path

from cyberdrop_dl import aio
from cyberdrop_dl.config import Config
from cyberdrop_dl.constants import FileExt
from cyberdrop_dl.crawlers import Registry, bunkr
from cyberdrop_dl.downloader.http import Downloader
from cyberdrop_dl.manager import Manager
from cyberdrop_dl.models.validators import to_yarl_url
from cyberdrop_dl.scrape_mapper import ScrapeMapper
from cyberdrop_dl.url_objects import ScrapeItem

import legacy  # Registers the additional sites with Cyberdrop-DL.
from file_history import FileHistory, source_digest, source_key


def catalog():
    sites = {}
    for cls in Registry.get_crawlers():
        info = cls.INFO
        if info.site == "RealDebrid":
            continue
        name = info.wiki_site or info.site
        if name == "RedGifs":
            name = "RedGIFs"
        domains = [info.primary_url.host.removeprefix("www."), *info.supported_domains, *cls.OLD_DOMAINS]
        sites[name] = list(dict.fromkeys(domains))
    return dict(sorted(sites.items(), key=lambda entry: entry[0].lower()))


def emit(data):
    print(json.dumps(data), flush=True)


async def private_permissions(path, mode):
    # CDL 10.18 explicitly sets completed files to 0666, overriding the user's umask.
    await asyncio.to_thread(path.chmod, mode & 0o700, follow_symlinks=False)


def protect_partial_files(client, progress, history, root):
    # This run has its own database. An existing .part cannot be attributed to it.
    original = client.mark_incomplete

    async def start(item, domain):
        if not item.is_segment:
            if progress.includes(item.ext.lower()):
                progress.sizes.setdefault(progress.key(item), item.size)
            path = item.download_folder / item.filename
            if (os.path.lexists(str(path) + ".part") or path.is_symlink()
                    or history.conflict(path, source_key(root, item))):
                for n in itertools.count(1):
                    other = path.with_name(f"{path.stem} ({n}){path.suffix}")
                    if not os.path.lexists(other) and not os.path.lexists(str(other) + ".part"):
                        item.filename = other.name
                        break
        await original(item, domain)

    client.mark_incomplete = start


class Transfer:
    """Track one link. Use sizes from the album first, then the actual response headers."""

    def __init__(self, kind):
        self.kind = kind
        self.title = None
        self.sizes = {}
        self.album_pending = set()
        self.pending = {}
        self.existing = []
        self.has_album = False
        self.last_bytes = 0
        self.last_existing = 0
        self.checking = False
        self.changed_at = time.monotonic()

    def includes(self, ext):
        types = {"images": FileExt.IMAGE, "videos": FileExt.VIDEO, "audio": FileExt.AUDIO}
        return self.kind == "all" or ext in types[self.kind]

    def album_files(self, files, history, root, stats):
        seen = set()
        for file in files:
            ext = Path(file.name).suffix.lower() or ".mp4"
            if self.includes(ext):
                key = ("bunkr", "/f/" + file.slug)
                if key in seen:
                    continue
                seen.add(key)
                size = int(file.size) if str(file.size).isdecimal() else None
                # The album already provides the stable file slug, before any per-file API call.
                saved = history.find(source_digest(root, *key), size)
                if saved:
                    self.existing.append(saved)
                    stats.prev_completed += 1
                    continue
                self.sizes[key] = size
                self.album_pending.add(key)
            yield file
        self.has_album = True

    @staticmethod
    def key(item):
        if item.domain == "bunkr" and item.referer.path.startswith("/f/"):
            return "bunkr", item.referer.path
        return item.id

    def track(self, client, history, root):
        protect_partial_files(client, self, history, root)
        complete = client.mark_completed

        async def mark_completed(item, domain):
            await complete(item, domain)
            if not item.is_segment and item.path:
                history.record(source_key(root, item), item.path)
                # The downloader can also recognize files saved before our local index existed.
                if not item.downloaded:
                    self.existing.append(item.path)

        client.mark_completed = mark_completed
        original = client.download_file

        async def download_file(domain, item):
            if item.is_segment:
                return await original(domain, item)
            key = self.key(item)
            self.pending[key] = item
            try:
                downloaded = await original(domain, item)
                if downloaded:
                    self.sizes[key] = item.size
                else:
                    self.sizes.pop(key, None)  # Already saved or filtered out.
                return downloaded
            finally:
                self.pending.pop(key, None)

        client.download_file = download_file

    def failures(self, ui):
        links = sum(error.count for error in ui.scrape_errors)
        # A Bunkr album identifies files before their download links are resolved.
        unresolved = min(links, len(self.album_pending)) if self.has_album else 0
        return ui.files.stats.failed + unresolved, links - unresolved

    def snapshot(self, mapper):
        ui = mapper.tui
        files = ui.files.stats
        failed, link_errors = self.failures(ui)
        active = ui.downloads.__json__()
        size = ui.downloads.bytes_downloaded
        for key, item in self.pending.items():
            if item.size:
                self.sizes[key] = item.size
        existing = len(self.existing)
        total = len(self.sizes) + existing
        scanned = mapper.task_mngr.scrape.done.is_set()
        total_bytes = None
        if self.sizes and (scanned or self.has_album) and all(self.sizes.values()):
            total_bytes = sum(self.sizes.values())
        if size != self.last_bytes or existing != self.last_existing:
            self.checking = size == self.last_bytes
            self.last_bytes, self.last_existing = size, existing
            self.changed_at = time.monotonic()
        idle = int(time.monotonic() - self.changed_at)
        current = ""
        prepared = None
        preparing = self.has_album and self.album_pending and not size
        if active:
            task = max(active, key=lambda t: t["speed"] or 0)
            current = next((item.filename for item in self.pending.values()
                            if str(item.url) == task["url"]), task["description"])
            phase = "receiving" if any(t["bytes_downloaded"] for t in active) else "waiting"
            if idle >= 5:
                phase = "waiting"
        elif preparing and idle < 5:
            phase = "preparing"
            prepared = total - len(self.album_pending) + failed - files.failed
        elif self.checking and idle < 5:
            phase = "checking"
        elif self.pending:
            item = next(iter(self.pending.values()))
            current = item.filename
            phase = "retry" if item.attempts > 1 else "request"
        elif preparing:
            phase = "waiting"
        elif total > files.completed + failed + existing:
            phase = "preparing"
        elif not scanned:
            phase = "search"
        else:
            phase = "finishing"
        if any(m.startswith("Merging ") for m in ui.status.__json__()["messages"]):
            phase = "merging"
        if total_bytes and not existing and not failed:
            fraction = size / total_bytes
        else:
            partial = sum(min(1, t["completed"] / t["size"]) for t in active if t["size"])
            fraction = (files.completed + existing + failed + partial) / total if total else 0
        return dict(
            phase=phase, current=current, parallel=len(active), size=size, total_bytes=total_bytes,
            idle=idle if phase in ("request", "waiting", "retry") and idle >= 5 else 0,
            speed=round(sum(t["speed"] or 0 for t in active)) if phase == "receiving" else 0,
            count=files.completed, total=total, existing=existing, prepared=prepared,
            failed=failed, link_errors=link_errors, skipped=files.skipped,
            percent=min(99, int(100 * fraction)),
        )

    async def report(self, mapper):
        while True:
            emit(self.snapshot(mapper))
            await asyncio.sleep(.35)


def error_message(ui):
    errors = [*ui.scrape_errors, *ui.download_errors]
    if errors:
        err = errors[0]
        msg = err.msg.lower()
        if err.code in (401, 403) or "login" in msg or "auth" in msg:
            return "Сайт ограничил доступ. Проверьте ссылку и авторизацию."
        if err.code in (404, 410):
            return "Файл или страница не найдены."
        if err.code == 429:
            return "Слишком много запросов. Повторите позже."
        if "unsupported" in msg or "unknown url" in msg:
            return "Этот адрес не поддерживается. Проверьте формат ссылки."
        if "space" in msg:
            return "Недостаточно места на диске."
        if "timeout" in msg or "timed out" in msg:
            return "Сайт не передал данные вовремя. Повторите позже."
        if any(s in msg for s in ("connect", "dns", "network", "ssl")):
            return "Не удалось подключиться к сайту. Проверьте сеть и повторите."
        if err.code:
            return f"Сайт вернул ошибку {err.code}."
        return "Не удалось получить файлы. Проверьте ссылку и доступ к сайту."
    if ui.files.stats.failed:
        return "Некоторые файлы не удалось сохранить."
    return ""


def result(manager, ui, progress):
    root = manager.config.download_folder.resolve()
    paths = [d.path.resolve() for d in manager.completed_downloads]
    saved = [p for p in paths if p.is_relative_to(root) and p.is_file() and p.stat().st_size]
    issue = error_message(ui)
    if len(saved) != len(paths):
        issue = "Часть файлов не найдена в папке загрузки."
    failed, link_errors = progress.failures(ui)
    outcome = dict(count=len(saved), size=sum(p.stat().st_size for p in saved),
                   existing=len(progress.existing), skipped=ui.files.stats.skipped,
                   failed=failed + len(paths) - len(saved), link_errors=link_errors, message=issue)
    if saved or progress.existing:
        outcome["directory"] = os.path.commonpath([p.parent for p in saved or progress.existing])
    if saved:
        outcome.update(status="partial" if issue else "done", filename=saved[0].name if len(saved) == 1 else "")
    elif ui.files.stats.prev_completed and not issue:
        outcome.update(status="existing", count=ui.files.stats.prev_completed)
        outcome.setdefault("directory", str(root))
    else:
        if ui.files.stats.skipped and not issue:
            issue = "Нет файлов выбранного типа. Попробуйте «Все файлы»."
        outcome.update(status="partial" if progress.existing else "error",
                       message=issue or "По ссылке нет доступных файлов.")
    return outcome


async def download(manager, url, progress):
    async with manager.database:
        mapper = ScrapeMapper(manager)
        ticker = asyncio.create_task(progress.report(mapper))
        try:
            async with mapper():
                await mapper.run((to_yarl_url(url),))
                mapper.shutdown()
        finally:
            ticker.cancel()
            with suppress(asyncio.CancelledError):
                await ticker
        outcome = result(manager, mapper.tui, progress)
        if progress.title:
            outcome["title"] = progress.title
        return outcome


def run(job):
    if os.name != "nt":
        aio.chmod = private_permissions
    kind = job["kind"]
    types = {k: kind in ("all", k) for k in ("videos", "images", "audio", "non_media")}
    folder = Path(job["folder"])
    folder.mkdir(exist_ok=True, parents=True)
    if not os.access(folder, os.W_OK):
        raise PermissionError
    # Avoid a PeerTube directory lookup unless the link has a PeerTube video or channel path.
    path = to_yarl_url(job["url"]).path
    peertube = path.startswith(("/w/", "/c/", "/videos/watch/")) or (
        path.startswith("/a/") and path.rstrip("/").endswith("/videos"))
    config = Config.model_validate({
        "download_folder": folder, "delete_empty_folders": False, "update_check": False,
        "subfolders": {"group_loose_files": False},
        "preallocate": False, "hashing": {"mode": "off", "dedupe": {"enabled": False}},
        "crawlers": {"disabled": [] if peertube else ["Peertube"]}, "filters": {"files": types},
        "ui": {"mode": "disabled", "show_stats": False}, "logs": {"http_traffic": False},
        "network": {"read_timeout": 60}, "min_free_space": "512MiB",
        "cookies": job.get("cookies") or None,
    })
    progress = Transfer(kind)
    setup = ScrapeItem.setup_as

    def record_title(item, title, item_type, *, album_id=None):
        setup(item, title, item_type, album_id=album_id)
        if not progress.title and not item.parents and title:
            # create_title adds the site name to the folder. The card already shows the domain.
            name = title.rpartition(" (")[0] if title.endswith(")") and " (" in title else title
            if name.strip() and name != "Untitled":
                progress.title = " ".join(name.split())[:300]
                emit({"title": progress.title})

    # Cyberdrop-DL reads Bunkr sizes but discards them before queuing the files.
    make_parser = bunkr._make_album_parser

    def album_parser():
        parse = make_parser()
        return lambda script: progress.album_files(parse(script), history, root, manager.scrape_mapper.tui.files.stats)

    root = folder.resolve()
    start = Downloader.run

    async def start_file(downloader, media_item, streams=None):
        if not media_item.is_segment and progress.includes(media_item.ext.lower()):
            key = progress.key(media_item)
            # Bunkr can resolve hundreds of file links before sending the first byte.
            if key in progress.album_pending:
                progress.album_pending.remove(key)
                if not progress.last_bytes:
                    progress.changed_at = time.monotonic()
            known_size = media_item.size or progress.sizes.get(key)
            saved = history.find(source_key(root, media_item), known_size)
            if saved:
                progress.existing.append(saved)
                progress.sizes.pop(key, None)
                downloader.tui.files.stats.prev_completed += 1
                return False
        return await start(downloader, media_item, streams)

    with closing(FileHistory(job.get("history"))) as history, Manager(config=config)() as manager:
        progress.track(manager.download_client, history, root)
        Downloader.run = start_file
        bunkr._make_album_parser = album_parser
        ScrapeItem.setup_as = record_title
        try:
            return aio.run(download(manager, job["url"], progress))
        finally:
            Downloader.run = start
            ScrapeItem.setup_as = setup
            bunkr._make_album_parser = make_parser


if __name__ == "__main__":
    os.umask(0o077)
    media = Path(__file__).resolve().with_name("media")
    if media.is_dir():
        os.environ["PATH"] = str(media) + os.pathsep + os.environ.get("PATH", "")
    if "--sites" in sys.argv:
        emit(catalog())
    else:
        try:
            emit(run(json.load(sys.stdin.buffer)))
        except (PermissionError, NotADirectoryError, FileExistsError):
            emit(dict(status="error", message="Нет доступа к папке. Выберите другую папку."))
