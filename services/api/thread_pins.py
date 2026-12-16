"""Pinned thread keys, one JSON file per login. Keys are opaque strings from the page."""

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path

MAX_PINNED = 1000


class PinFull(Exception):
    pass


class PinStore:
    def __init__(self, directory, *, field="pinned_threads", newest_first=False):
        self.directory = Path(directory)
        self.field = field
        self.newest_first = newest_first
        # The API is one process with many threads, so a process lock serialises read-modify-write.
        self.lock = threading.Lock()

    def path(self, user):
        return self.directory / (hashlib.sha256(user.encode("utf-8")).hexdigest()[:32] + ".json")

    def get(self, user, *, for_update=False):
        try:
            keys = json.loads(self.path(user).read_text(encoding="utf-8"))[self.field]
        except FileNotFoundError:
            return []
        except OSError:
            if for_update:
                raise
            return []
        except (ValueError, KeyError, TypeError):
            return []
        return keys if isinstance(keys, list) and all(isinstance(key, str) for key in keys) else []

    def set(self, user, key, pinned):
        with self.lock:
            keys = self.get(user, for_update=True)
            if pinned == (key in keys):
                return keys
            if pinned and len(keys) >= MAX_PINNED:
                raise PinFull()
            keys = (([key] + keys if self.newest_first else keys + [key])
                    if pinned else [k for k in keys if k != key])
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({self.field: keys}, handle, ensure_ascii=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp, self.path(user))
            except BaseException:
                Path(temp).unlink(missing_ok=True)
                raise
            return keys
