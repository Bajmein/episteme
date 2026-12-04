"""Rotating ``.tar.gz`` backups of a vault's writable zones and its config file."""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import os
import sqlite3
import stat
import tarfile
import tempfile
import time
from pathlib import Path

from episteme.perms import make_private_dir
from episteme.vault import CONFIG_FILE, DOCS, READ_ONLY, Vault

PREFIX = "episteme-"
SUFFIX = ".tar.gz"
STALE_TMP_SECONDS = 3600
SEAL_LENGTH = 12
STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
TMP_PREFIX = ".episteme-backup-"
TMP_GLOB = f"{TMP_PREFIX}*.tmp"
# Docs zones hold third-party pages that /episteme-docs:docs can download again.
SKIPPED_MODES = (READ_ONLY, DOCS)
MESSAGES_DB = ".index/messages.db"
logger = logging.getLogger(__name__)


def _members(vault: Vault) -> list[tuple[str, os.stat_result]]:
    """Notes of the backed-up zones plus the config file, sorted by relative path."""
    found = [
        (rel, st) for rel, st in vault.iter_notes() if vault.mode_for(rel) not in SKIPPED_MODES
    ]
    try:
        config = (vault.root / CONFIG_FILE).lstat()
    except OSError:
        config = None  # A vault without its config file is still backed up: only notes go in.
    if config is not None and stat.S_ISREG(config.st_mode):
        found.append((CONFIG_FILE, config))
    return sorted(found, key=lambda item: item[0])


def _messages_files(vault: Vault) -> list[tuple[str, os.stat_result]]:
    """``messages.db`` and its WAL, as stat entries for the seal (cheap: nothing is read)."""
    found = []
    for rel in (MESSAGES_DB, f"{MESSAGES_DB}-wal"):
        try:
            found.append((rel, (vault.root / rel).stat()))
        except OSError:
            continue  # Absent: the vault has no message database (or no WAL right now).
    return found


def _seal(members: list[tuple[str, os.stat_result]]) -> str:
    lines = sorted(f"{rel}\0{st.st_mtime_ns}\0{st.st_size}" for rel, st in members)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:SEAL_LENGTH]


def _copy_messages(vault: Vault, tmp_dir: Path) -> Path | None:
    """Consistent copy of ``messages.db`` (SQLite online backup) in ``tmp_dir``.

    None if the database is absent, locked or corrupt: the notes are backed up anyway.
    """
    src = vault.root / MESSAGES_DB
    if not src.is_file():
        return None
    copy = tmp_dir / "messages.db"
    try:
        source = sqlite3.connect(f"{src.as_uri()}?mode=ro", uri=True)
        try:
            target = sqlite3.connect(copy)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    except (sqlite3.Error, OSError) as exc:
        logger.warning("backup: skipping %s, %s", MESSAGES_DB, exc)
        return None
    return copy


def run(vault: Vault, dest: Path, keep: int, now: dt.datetime | None = None) -> Path | None:
    """Write a .tar.gz of the writable zones, episteme.toml and messages.db to dest.

    None if unchanged.
    """
    members = _members(vault)
    seal = _seal(members + _messages_files(vault))
    dest = Path(dest)
    if not dest.is_dir():  # an existing destination may be shared: leave its mode alone
        make_private_dir(dest)

    if _unchanged(dest, seal):
        _rotate(dest, keep)
        return None

    stamp = (now or dt.datetime.now(dt.UTC)).strftime(STAMP_FORMAT)
    # The database copy lives in the system temp dir, apart from the archives in ``dest``.
    with tempfile.TemporaryDirectory(prefix="episteme-messages-") as tmp_dir:
        snapshot = _copy_messages(vault, Path(tmp_dir))
        if snapshot is None and (vault.root / MESSAGES_DB).is_file():
            # The copy failed: seal without the database so that the next run retries it,
            # but do not pile up identical database-less archives meanwhile.
            seal = _seal(members)
            if _unchanged(dest, seal):
                _rotate(dest, keep)
                return None
        final = dest / f"{PREFIX}{stamp}-{seal}{SUFFIX}"
        _write_archive(vault, members, dest, final, snapshot)

    _rotate(dest, keep)
    return final


def _unchanged(dest: Path, seal: str) -> bool:
    """Whether the newest archive in ``dest`` already carries ``seal``."""
    existing = sorted(p.name for p in dest.glob(f"{PREFIX}*{SUFFIX}"))
    return bool(existing) and existing[-1].endswith(f"-{seal}{SUFFIX}")


def _write_archive(
    vault: Vault,
    members: list[tuple[str, os.stat_result]],
    dest: Path,
    final: Path,
    snapshot: Path | None = None,
) -> None:
    """Write the members to a temp file in ``dest`` and move it to ``final``."""
    fd, tmp_name = tempfile.mkstemp(dir=dest, prefix=TMP_PREFIX, suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with tarfile.open(tmp, "w:gz") as tar:
            for rel, _ in members:
                try:
                    tar.add(vault.root / rel, arcname=rel)
                except FileNotFoundError:
                    continue
            if snapshot is not None:
                tar.add(snapshot, arcname=MESSAGES_DB)
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _rotate(dest: Path, keep: int) -> None:
    archives = sorted(dest.glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: p.name)
    keep = max(keep, 1)  # never delete the newest archive
    for old in archives[: max(len(archives) - keep, 0)]:
        old.unlink(missing_ok=True)
    cutoff = time.time() - STALE_TMP_SECONDS
    for tmp in dest.glob(TMP_GLOB):
        try:
            if tmp.stat().st_mtime < cutoff:
                tmp.unlink()
        except OSError:
            continue  # A stale temp file we cannot stat or remove is retried on the next backup.
