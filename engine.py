"""One isolated Cyberdrop-DL run. Only structured progress leaves this process."""

import asyncio
import itertools
import json
import os
import sys
from contextlib import suppress
from pathlib import Path

from cyberdrop_dl import aio
from cyberdrop_dl.config import Config
from cyberdrop_dl.crawlers import Registry
from cyberdrop_dl.manager import Manager
from cyberdrop_dl.models.validators import to_yarl_url
from cyberdrop_dl.scrape_mapper import ScrapeMapper

import legacy  # Registers the additional sites with Cyberdrop-DL.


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


def protect_partial_files(client):
    # This run has its own database. An existing .part cannot be attributed to it.
    original = client.mark_incomplete

    async def start(item, domain):
        if not item.is_segment:
            path = item.download_folder / item.filename
            if os.path.lexists(str(path) + ".part") or path.is_symlink():
                for n in itertools.count(1):
                    other = path.with_name(f"{path.stem} ({n}){path.suffix}")
                    if not os.path.lexists(other) and not os.path.lexists(str(other) + ".part"):
                        item.filename = other.name
                        break
        await original(item, domain)

    client.mark_incomplete = start


def snapshot(mapper):
    ui = mapper.tui
    files = ui.files.stats
    active = ui.downloads.__json__()
    waiting = ui.downloads.get_queue()
    progress = sum(min(1, t["completed"] / t["size"]) for t in active if t["size"])
    total = files.completed + files.failed + len(active) + waiting
    return dict(
        size=ui.downloads.bytes_downloaded,
        speed=round(sum(t["speed"] or 0 for t in active)),
        count=files.completed,
        total=total,
        percent=min(99, int(100 * (files.completed + files.failed + progress) / total)) if total else 0,
    )


async def report(mapper):
    while True:
        emit(snapshot(mapper))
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
        if any(s in msg for s in ("timeout", "timed out", "connect", "dns", "network", "ssl")):
            return "Не удалось подключиться к сайту. Проверьте сеть и повторите."
        if err.code:
            return f"Сайт вернул ошибку {err.code}."
        return "Не удалось получить файлы. Проверьте ссылку и доступ к сайту."
    if ui.files.stats.failed:
        return "Некоторые файлы не удалось сохранить."
    return ""


def result(manager, ui):
    root = manager.config.download_folder.resolve()
    paths = [d.path.resolve() for d in manager.completed_downloads]
    saved = [p for p in paths if p.is_relative_to(root) and p.is_file() and p.stat().st_size]
    issue = error_message(ui)
    if len(saved) != len(paths):
        issue = "Часть файлов не найдена в папке загрузки."
    if not saved:
        if ui.files.stats.prev_completed and not issue:
            return dict(status="existing", count=ui.files.stats.prev_completed, directory=str(root))
        elif ui.files.stats.skipped and not issue:
            issue = "Нет файлов выбранного типа. Попробуйте «Все файлы»."
        return dict(status="error", count=0, message=issue or "По ссылке нет доступных файлов.")
    return dict(status="partial" if issue else "done", message=issue, count=len(saved),
                size=sum(p.stat().st_size for p in saved),
                directory=os.path.commonpath([p.parent for p in saved]),
                filename=saved[0].name if len(saved) == 1 else "")


async def download(manager, url):
    async with manager.database:
        mapper = ScrapeMapper(manager)
        ticker = asyncio.create_task(report(mapper))
        try:
            async with mapper():
                await mapper.run((to_yarl_url(url),))
                mapper.shutdown()
        finally:
            ticker.cancel()
            with suppress(asyncio.CancelledError):
                await ticker
        return result(manager, mapper.tui)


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
    with Manager(config=config)() as manager:
        protect_partial_files(manager.download_client)
        return aio.run(download(manager, job["url"]))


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
