"""Activity log: one row per tool call in ``<vault>/.index/activity.db``."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from episteme.memory.secrets import redact_secrets
from episteme.perms import make_private_dir, restrict_db
from episteme.vault import INDEX_DIR

SCHEMA_VERSION = 2
RETENTION_DAYS = 180
MAX_PATHS = 30
MAX_STRING = 200
MAX_DEPTH = 4  # nesting kept in a logged argument; deeper containers become "[...]"
MAX_ITEMS = 50  # items kept per logged list or dict
MAX_WALK_DEPTH = 3
CONNECT_TIMEOUT_S = 5.0
BUSY_TIMEOUT_MS = 5000
ARG_KEYS = (
    "mode", "action", "type", "path", "note", "notes", "file", "relative_path", "query",
    "tags", "status", "zone", "heading", "lines", "limit", "match", "title", "task",
    "trigger", "source", "reason", "origin", "slug", "to", "urgent",
)  # fmt: skip
_MD_IN_PARENS = re.compile(r"\(([^()\s]+\.md)\)")

_SCHEMA = """
create table calls (
    id integer primary key,
    at text, pid integer, session text, tool text, hook_event text, project text,
    args text, paths text, chars integer, ms integer, ok integer, client text
);
create index calls_at on calls (at);
create index calls_tool on calls (tool);
"""


def _clip(value: Any, depth: int = 0) -> Any:
    """``value`` with credentials redacted, strings cut and containers capped."""
    if isinstance(value, str):
        return redact_secrets(value)[:MAX_STRING]
    if isinstance(value, (list, tuple, dict)):
        return _clip_container(value, depth)
    return value


def _clip_container(value: list[Any] | tuple[Any, ...] | dict[Any, Any], depth: int) -> Any:
    if depth >= MAX_DEPTH:
        return "[...]"
    if isinstance(value, dict):
        items = list(value.items())[:MAX_ITEMS]
        return {_clip(str(k), depth + 1): _clip(v, depth + 1) for k, v in items}
    return [_clip(v, depth + 1) for v in value[:MAX_ITEMS]]


def _walk(node: Any, depth: int, found: list[str]) -> None:
    if depth > MAX_WALK_DEPTH:
        return
    if isinstance(node, dict):
        _walk_dict(node, depth, found)
    elif isinstance(node, list):
        _walk_list(node, depth, found)


def _collect_key(key: str, value: Any, found: list[str]) -> bool:
    """Collect the strings under a ``path``/``paths`` key; False for any other key or shape."""
    if key == "path" and isinstance(value, str):
        found.append(value)
        return True
    if key == "paths" and isinstance(value, list):
        found.extend(v for v in value if isinstance(v, str))
        return True
    return False


def _walk_dict(node: dict[str, Any], depth: int, found: list[str]) -> None:
    for key, value in node.items():
        if not _collect_key(key, value, found):
            _walk(value, depth + 1, found)


def _walk_list(node: list[Any], depth: int, found: list[str]) -> None:
    for item in node:
        _walk(item, depth + 1, found)


def extract_paths(text: str) -> list[str]:
    """Vault paths that appear in a tool result (JSON ``path``/``paths`` or ``(x.md)``)."""
    found: list[str] = []
    if text.lstrip().startswith(("{", "[")):
        try:
            _walk(json.loads(text), 0, found)
        except ValueError:
            # Not valid JSON after all: the ``(x.md)`` scan below still applies.
            pass
    found.extend(_MD_IN_PARENS.findall(text))
    return list(dict.fromkeys(found))[:MAX_PATHS]


def _read_paths(text: str) -> list[str]:
    """The notes a ``read`` result opened: its top ``path`` or each entry of ``notes``.

    The neighbours under ``links`` and the ``(x.md)`` links in the body were not read.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    entries = data["notes"] if isinstance(data.get("notes"), list) else [data]
    found = [e["path"] for e in entries if isinstance(e, dict) and isinstance(e.get("path"), str)]
    return list(dict.fromkeys(found))[:MAX_PATHS]


def call_paths(tool: str, text: str) -> list[str]:
    """Vault paths to log for one call: the notes read for ``read``, every path otherwise."""
    return _read_paths(text) if tool == "read" else extract_paths(text)


def used_paths(db_path: Path, since: datetime) -> set[str]:
    """Paths delivered by ``read`` or ``context`` since ``since``; empty if the log is unreadable.

    Opens the log read-only, so it never creates the database.
    """
    if not db_path.is_file():
        return set()
    cutoff = since.astimezone(UTC).isoformat(timespec="seconds")
    try:
        conn = sqlite3.connect(
            f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=CONNECT_TIMEOUT_S
        )
        try:
            rows = conn.execute(
                "select paths from calls where tool in ('read', 'context') and at >= ?",
                (cutoff,),
            ).fetchall()
        finally:
            conn.close()
        found: set[str] = set()
        for (raw,) in rows:
            found.update(p for p in json.loads(raw or "[]") if isinstance(p, str))
    except (sqlite3.Error, ValueError, OSError):
        return set()
    return found


def _text(value: Any) -> str | None:
    """A non-empty string argument, redacted when it looks like a credential."""
    if not isinstance(value, str) or not value:
        return None
    return _clip(value)


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring ``calls`` to ``SCHEMA_VERSION``: v1 gains ``client`` in place, older is rebuilt."""
    version = conn.execute("pragma user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    # One transaction: a crash never leaves the new column without its user_version.
    conn.execute("begin immediate")
    try:
        if version == 1:
            conn.execute("alter table calls add column client text")
        else:
            conn.execute("drop table if exists calls")
            for statement in filter(str.strip, _SCHEMA.split(";")):
                conn.execute(statement)
        conn.execute(f"pragma user_version = {SCHEMA_VERSION}")
        conn.execute("commit")
    except Exception:
        conn.execute("rollback")
        raise


class Activity:
    """Best-effort call log; ``record`` never raises."""

    def __init__(self, vault_root: Path) -> None:
        self.db_path = Path(vault_root) / INDEX_DIR / "activity.db"
        self._conn: sqlite3.Connection | None = None
        self._pruned = False

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            make_private_dir(self.db_path.parent)
            conn = sqlite3.connect(
                self.db_path,
                timeout=CONNECT_TIMEOUT_S,
                isolation_level=None,
                check_same_thread=False,
            )
            try:
                conn.execute("pragma journal_mode = wal")
                conn.execute(f"pragma busy_timeout = {BUSY_TIMEOUT_MS}")
                restrict_db(self.db_path)
                _migrate(conn)
            except Exception:
                conn.close()
                raise
            self._conn = conn
        return self._conn

    def record(
        self,
        tool: str,
        arguments: dict[str, Any] | None,
        text: str,
        ms: int,
        ok: bool,
        client: str | None = None,
        session: str | None = None,
    ) -> None:
        """Log one call; ``session`` is used when ``arguments`` carry none (agy's ``_meta``)."""
        try:
            if os.environ.get("EPISTEME_ACTIVITY") == "0":
                return
            arguments = arguments if isinstance(arguments, dict) else {}
            conn = self._connect()
            now = datetime.now(UTC)
            if not self._pruned:
                self._pruned = True
                cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat(timespec="seconds")
                conn.execute("delete from calls where at < ?", (cutoff,))
            args = {k: _clip(arguments[k]) for k in ARG_KEYS if k in arguments}
            text = text or ""
            conn.execute(
                "insert into calls (at, pid, session, tool, hook_event, project, args,"
                " paths, chars, ms, ok, client) values (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    now.isoformat(timespec="seconds"),
                    os.getpid(),
                    _text(arguments.get("session")) or _text(session),
                    tool,
                    _text(arguments.get("hook_event")),
                    _text(arguments.get("project")),
                    json.dumps(args, ensure_ascii=False, default=str),
                    json.dumps(call_paths(tool, text), ensure_ascii=False),
                    len(text),
                    int(ms),
                    1 if ok else 0,
                    _text(client),
                ),
            )
        except Exception:  # nosec B110
            pass

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # nosec B110
                pass
            self._conn = None
