"""Per-user serialization lock for submissions.

One user, one submission at a time — across threads in this process
and, with the file lock, across processes on the same machine. A lock
that cannot be taken is reported, never waited on forever and never
stolen while fresh. Stale file locks (older than ``stale_after``
seconds) may be reclaimed, and only by the recorded owner token may a
lock be released.
"""

from __future__ import annotations

import os
import re
import threading
import time
import secrets
from contextlib import contextmanager
from pathlib import Path


class LockUnavailable(RuntimeError):
    pass


_registry_guard = threading.Lock()
_registry: dict[str, threading.Lock] = {}


def _thread_lock(user_id: str) -> threading.Lock:
    with _registry_guard:
        return _registry.setdefault(str(user_id), threading.Lock())


@contextmanager
def user_serialization_lock(user_id, timeout=0):
    """Serialize submissions for one user within this process.

    ``timeout=0`` (default) fails fast with LockUnavailable instead of
    queueing a second submission behind the first.
    """
    lock = _thread_lock(user_id)
    acquired = lock.acquire(timeout=timeout) if timeout else \
        lock.acquire(blocking=False)
    if not acquired:
        raise LockUnavailable(
            f"a submission is already in progress for user {user_id!r}")
    try:
        yield
    finally:
        lock.release()


class FileUserLock:
    """Cross-process per-user lock via an O_EXCL lock file."""

    def __init__(self, directory, user_id, stale_after=900):
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(user_id)) or "default"
        self.path = Path(directory) / f"submit-{safe}.lock"
        self.user_id = str(user_id)
        self.stale_after = float(stale_after)
        self._token = secrets.token_hex(16)
        self._held = False

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self._is_stale():
                    try:
                        self.path.unlink()
                    except OSError:
                        return False
                    continue
                return False
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(f"{self._token}\n{os.getpid()}\n{time.time()}\n")
            self._held = True
            return True
        return False

    def _is_stale(self) -> bool:
        try:
            return (time.time() - self.path.stat().st_mtime) > self.stale_after
        except OSError:
            return False

    def release(self) -> bool:
        if not self._held:
            return False
        try:
            owner = self.path.read_text(encoding="utf-8").splitlines()[0]
        except (OSError, IndexError):
            owner = None
        self._held = False
        if owner != self._token:
            return False  # someone else's lock now; never delete it
        try:
            self.path.unlink()
            return True
        except OSError:
            return False

    def __enter__(self):
        if not self.acquire():
            raise LockUnavailable(
                f"a submission is already in progress for user "
                f"{self.user_id!r}")
        return self

    def __exit__(self, *exc):
        self.release()
        return False
