"""Owner-only permissions for the vault's folders and databases (POSIX; a no-op on Windows)."""

from __future__ import annotations

import os
from itertools import takewhile
from pathlib import Path

DIR_MODE = 0o700
FILE_MODE = 0o600
_SIDE_SUFFIXES = ("", "-wal", "-shm")


def make_private_dir(path: Path) -> None:
    """Create ``path`` (and parents) and restrict it, and the parents it created, to its owner."""
    created = list(takewhile(lambda p: not p.exists(), path.parents))
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        return
    for each in (path, *created):
        try:
            os.chmod(each, DIR_MODE)
        except OSError:
            continue  # Not ours to change (shared mount): the databases are restricted anyway.


def restrict_db(path: Path) -> None:
    """Restrict a SQLite file and its WAL side files to their owner."""
    if os.name == "nt":
        return
    for suffix in _SIDE_SUFFIXES:
        try:
            os.chmod(f"{path}{suffix}", FILE_MODE)
        except OSError:
            continue  # Absent side file, or not ours to change.
