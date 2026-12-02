"""Tests for the rotating vault backup."""

from __future__ import annotations

import datetime as dt
import sqlite3
import tarfile
from pathlib import Path

import pytest

from episteme import backup
from episteme.vault import Vault


def _names(path: Path) -> list[str]:
    with tarfile.open(path, "r:gz") as tar:
        return tar.getnames()


def _touch(vault: Path, text: str) -> None:
    note = next((vault / "memory").rglob("*.md"))
    with note.open("a", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _at(n: int) -> dt.datetime:
    return dt.datetime(2026, 11, 13, 10, 0, n, tzinfo=dt.UTC)


def test_contents(vault: Path, tmp_path: Path) -> None:
    out = backup.run(Vault(vault), tmp_path / "bk", keep=3)
    assert out is not None
    names = _names(out)
    assert "episteme.toml" in names
    assert any(n.startswith("memory/") for n in names)
    assert not any(n.startswith("docs/claude-code/") for n in names)
    assert not any(".index" in n for n in names)


def test_unchanged_returns_none(vault: Path, tmp_path: Path) -> None:
    dest = tmp_path / "bk"
    assert backup.run(Vault(vault), dest, keep=3) is not None
    assert backup.run(Vault(vault), dest, keep=3, now=_at(5)) is None
    assert len(list(dest.glob("episteme-*.tar.gz"))) == 1


def test_change_creates_new_archive(vault: Path, tmp_path: Path) -> None:
    dest = tmp_path / "bk"
    first = backup.run(Vault(vault), dest, keep=3, now=_at(1))
    _touch(vault, "\nmore\n")
    second = backup.run(Vault(vault), dest, keep=3, now=_at(2))
    assert second is not None and second != first


def test_keep_rotates(vault: Path, tmp_path: Path) -> None:
    dest = tmp_path / "bk"
    made = []
    for i in range(3):
        _touch(vault, f"\nedit {i}\n")
        made.append(backup.run(Vault(vault), dest, keep=2, now=_at(i)))
    left = sorted(p.name for p in dest.glob("episteme-*.tar.gz"))
    assert left == sorted(p.name for p in made[1:] if p)


def test_failure_leaves_no_temp(
    vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "bk"

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(tarfile, "open", boom)
    with pytest.raises(OSError, match="disk full"):
        backup.run(Vault(vault), dest, keep=2)
    assert list(dest.iterdir()) == []


def _messages_db(vault: Path, rows: list[str]) -> Path:
    db = vault / ".index" / "messages.db"
    db.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(db)
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS messages (body TEXT)")
        con.executemany("INSERT INTO messages VALUES (?)", [(r,) for r in rows])
    con.close()
    return db


def test_messages_db_is_archived_as_a_valid_sqlite_copy(vault: Path, tmp_path: Path) -> None:
    _messages_db(vault, ["hola", "chao"])

    out = backup.run(Vault(vault), tmp_path / "bk", keep=3)

    assert out is not None
    assert ".index/messages.db" in _names(out)
    with tarfile.open(out, "r:gz") as tar:
        tar.extract(".index/messages.db", tmp_path / "restored", filter="data")
    con = sqlite3.connect(tmp_path / "restored" / ".index" / "messages.db")
    assert con.execute("SELECT body FROM messages ORDER BY rowid").fetchall() == [
        ("hola",),
        ("chao",),
    ]
    con.close()
    assert list((tmp_path / "bk").glob(f"{backup.TMP_PREFIX}*")) == []


def test_change_only_in_messages_db_creates_new_archive(vault: Path, tmp_path: Path) -> None:
    _messages_db(vault, ["uno"])
    first = backup.run(Vault(vault), tmp_path / "bk", keep=3, now=_at(1))
    assert backup.run(Vault(vault), tmp_path / "bk", keep=3, now=_at(2)) is None

    _messages_db(vault, ["dos"])
    second = backup.run(Vault(vault), tmp_path / "bk", keep=3, now=_at(3))

    assert first is not None
    assert second is not None
    assert second != first


def test_corrupt_messages_db_is_skipped_and_notes_are_still_backed_up(
    vault: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = vault / ".index" / "messages.db"
    db.parent.mkdir(exist_ok=True)
    db.write_bytes(b"this is not a sqlite database" * 100)

    out = backup.run(Vault(vault), tmp_path / "bk", keep=3)

    assert out is not None
    assert ".index/messages.db" not in _names(out)
    assert any(name.endswith(".md") for name in _names(out))
    assert ".index/messages.db" in caplog.text


def test_failed_messages_copy_is_retried_once_the_database_recovers(
    vault: Path, tmp_path: Path
) -> None:
    db = vault / ".index" / "messages.db"
    db.parent.mkdir(exist_ok=True)
    db.write_bytes(b"this is not a sqlite database" * 100)
    bk = tmp_path / "bk"
    assert backup.run(Vault(vault), bk, keep=5, now=_at(1)) is not None
    assert backup.run(Vault(vault), bk, keep=5, now=_at(2)) is None  # no pile-up

    db.unlink()
    _messages_db(vault, ["ya"])
    out = backup.run(Vault(vault), bk, keep=5, now=_at(3))

    assert out is not None
    assert ".index/messages.db" in _names(out)
