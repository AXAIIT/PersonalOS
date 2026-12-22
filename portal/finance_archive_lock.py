"""Cross-process locks for the local archive writers."""

import os
from contextlib import contextmanager

from django.conf import settings


@contextmanager
def exclusive(name):
    path = settings.DATA_ROOT / name
    with path.open("a+b") as lock:
        lock.seek(0, 2)
        if not lock.tell():
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(f"Archive operation already running: {name}") from exc
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError(f"Archive operation already running: {name}") from exc
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
