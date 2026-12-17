"""Local index of completed downloads. Source URLs are never stored here."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import suppress
from pathlib import Path


def stamp(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise OSError("Not a regular file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def source_key(root, item):
    # Bunkr signs its CDN links for each request. The file slug stays the same.
    if item.domain == "bunkr" and item.referer.path.startswith("/f/"):
        source = item.referer.path
    elif item.domain == "redgifs":
        source = item.url.path
    else:
        source = str(item.url)
    return source_digest(root, item.domain, source)


def source_digest(root, domain, source):
    identity = json.dumps([os.path.normcase(root), domain, source])
    return hashlib.sha256(identity.encode()).digest()


class FileHistory:
    def __init__(self, path):
        self.db = None
        if path:
            with suppress(sqlite3.Error):
                self.db = sqlite3.connect(path, autocommit=True, timeout=1)
                self.db.execute("CREATE TABLE IF NOT EXISTS files (source BLOB, path TEXT PRIMARY KEY, stamp TEXT)")
                self.db.execute("CREATE INDEX IF NOT EXISTS by_source ON files(source)")

    def close(self):
        if self.db:
            self.db.close()

    def find(self, key, expected_size):
        if self.db:
            with suppress(OSError, sqlite3.Error):
                row = self.db.execute("SELECT path, stamp FROM files WHERE source=? ORDER BY rowid DESC LIMIT 1",
                                      (key,)).fetchone()
                if row:
                    path = Path(row[0])
                    info = stamp(path)
                    if (str(info) == row[1] and (not expected_size or info[2] == expected_size)
                            and path.resolve(strict=True) == path):
                        return path
        return None

    def conflict(self, path, key):
        if self.db and path.exists():
            with suppress(OSError, sqlite3.Error):
                row = self.db.execute("SELECT source, stamp FROM files WHERE path=?", (str(path),)).fetchone()
                return bool(row and row != (key, str(stamp(path))))
        return False

    def record(self, key, path):
        if self.db:
            with suppress(OSError, sqlite3.Error):
                info = stamp(path)
                if info[2] and path.resolve(strict=True) == path:
                    self.db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (key, str(path), str(info)))

    def moved(self, source, original, target):
        if self.db:
            with suppress(OSError, sqlite3.Error):
                self.db.execute("UPDATE OR REPLACE files SET path=?, stamp=? WHERE path=? AND stamp=?",
                                (str(target), str(stamp(target)), str(source), str(original)))
