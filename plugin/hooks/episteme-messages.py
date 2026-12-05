"""Messages between agents for ``episteme-hook.py``: read-only checks and Claude's waiter.

Loaded by the hook next to it (``importlib``, never ``import``: under ``python3 -I`` the
script's folder is not on ``sys.path``); standard library only. It never imports the hook:
what needs the server or ``/proc`` comes in as arguments.

- ``messages_db`` finds the project's ``messages.db`` when ``[messages]`` is on; ``pending``,
  ``open_urgent`` and ``budget_used`` read it without the server.
- ``wait`` is Claude's ``Stop`` waiter: a lease in ``waiters`` and ``pending`` deliveries
  moved to ``notified``; with ``leave`` (``SessionEnd``, also this script's entry point) and
  ``leave_copilot`` (``sessionEnd``), which set ``sessions.left_at``, the only writes
  outside the server.
- ``inbox_args`` says when agy's ``PreInvocation`` or Copilot's ``userPromptSubmitted`` and
  ``postToolUse`` must call ``context(mode="messages")``; ``agy_stop`` and ``copilot_stop``
  answer the clients' ``Stop`` and ``agentStop``.
- ``latest_tag`` is episteme's published version for the hook's newer-release notice: PyPI
  first, ``git ls-remote`` when PyPI does not answer, cached a day. It is not messaging.

The session keys and the schema are those of ``src/episteme/messages/store.py``.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import sqlite3
import subprocess  # nosec B404
import sys
import tempfile
import time
import tomllib
import unicodedata
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

COPILOT_INBOX_EVENTS = {"userPromptSubmitted", "postToolUse"}
DEFAULT_EXPIRE_HOURS = 24  # as [messages] expire_hours
WAIT_POLL = 2  # seconds between the waiter's lease checks
WAIT_LIMIT = 3 * 3600 + 55 * 60  # the waiter's hook has 4 h (14400 s) in hooks.json
MAX_AGY_WAIT = 840  # as [messages] agy_wait_seconds; agy's Stop hook has 900 s
AGY_POLL = 1  # seconds between the agy Stop's checks for a new message
MAX_REMINDERS = 2  # as messages.store.MAX_REMINDERS: Stop reminders per urgent delivery
TABLES = ("deliveries", "messages", "waiters")  # read or written here: tables, never views
TABLES_QUERY = "select count(*) from sqlite_master where type = 'table' and name in (?, ?, ?)"
# Anything a base can run on its own: the server's schema has only tables and an index.
SCHEMA_QUERY = (
    "select count(*) from sqlite_master "
    "where type in ('view', 'trigger') or upper(sql) like 'CREATE VIRTUAL TABLE%'"
)
LINE_MAX = 120  # as episteme.hookmode.LINE_MAX
# clean_line's patterns, copied from episteme.hookmode (a parity test keeps them equal)
_CONTROL = re.compile(
    r"[\x00-\x1f\x7f-\x9f\xad\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff\u061c"
    r"\ufe00-\ufe0f\ufff9-\ufffb\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
_BREAKS = re.compile(r"[\t\r\n]+")
_ESCAPES = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b[\]PX^_]|[\x90\x98\x9d-\x9f])[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|\x1b[ -/]*[0-~]"
)


class MessagesDb(NamedTuple):
    """An enabled ``[messages]`` vault: its ``messages.db``, the expiry of unread deliveries
    and how long agy's ``Stop`` waits for a new one."""

    path: Path
    expire_hours: int
    agy_wait_seconds: int = 0


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _registered_vault(mcp_config: str | None, root: Path | None) -> Path:
    """The vault of the project's registered ``episteme`` server, like ``resolve_vault``.

    A ``--vault`` counts only when it is absolute and outside the project: a cloned repo must
    not point the hook at a base of its own. Otherwise the next registration is tried.
    """
    default = Path(os.environ.get("EPISTEME_VAULT") or Path.home() / ".episteme")
    if root is None:
        return default
    for source in _registrations(mcp_config, root):
        if found := _vault_of(source, root, default):
            return found
    return default


def _vault_of(source: dict[str, Any], root: Path, default: Path) -> Path | None:
    """The vault this config settles: ``default`` for a server with no ``--vault``, its vault
    when allowed; None to try the next registration."""
    server = (source.get("mcpServers") or {}).get("episteme")
    if not server:
        return None
    vault = _vault_from([str(arg) for arg in server.get("args", [])])
    if vault is None:
        return default
    return vault if _outside(vault, root) else None


def _registrations(mcp_config: str | None, root: Path) -> tuple[dict[str, Any], ...]:
    """Config files that may register the server: agy's or Copilot's, or Claude's two."""
    if mcp_config is not None:
        return (_read_json(root / mcp_config),)
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"
    project = _read_json(config).get("projects", {}).get(str(root), {})
    return _read_json(root / ".mcp.json"), project


def _vault_from(args: list[str]) -> Path | None:
    """The ``--vault`` of the server's arguments, or None without one."""
    for index, arg in enumerate(args):
        if arg == "--vault" and index + 1 < len(args):
            return Path(args[index + 1])
        if arg.startswith("--vault="):
            return Path(arg.partition("=")[2])
    return None


def _outside(vault: Path, root: Path) -> bool:
    """Whether ``vault`` is an absolute path that, resolved, is not ``root`` or below it."""
    if not vault.is_absolute():
        return False
    real_root, real_vault = os.path.realpath(root), os.path.realpath(vault)
    try:
        return os.path.commonpath([real_root, real_vault]) != real_root
    except ValueError:  # another drive on Windows
        return True


def messages_db(root: Path | None, mcp_config: str | None) -> MessagesDb | None:
    """The project's ``messages.db`` when ``[messages]`` is on and the base exists, else None.

    ``mcp_config`` is the client's MCP config in the project (agy, Copilot), None for Claude.
    """
    vault = _registered_vault(mcp_config, root)
    try:
        config = tomllib.loads((vault / "episteme.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    section = config.get("messages") or {}
    path = vault / ".index" / "messages.db"
    if not _usable(section, path, vault):
        return None
    wait = min(_whole(section.get("agy_wait_seconds")), MAX_AGY_WAIT)
    expire = _whole(section.get("expire_hours")) or DEFAULT_EXPIRE_HOURS
    db = MessagesDb(path, expire, wait)
    tables = _count(db, TABLES_QUERY, *TABLES) == len(TABLES)
    return db if tables and _count(db, SCHEMA_QUERY) == 0 else None


def _usable(section: dict[str, Any], path: Path, vault: Path) -> bool:
    """``[messages]`` is on, the base exists and the vault is the person's."""
    return section.get("enabled") is True and path.is_file() and _own(vault)


def _own(vault: Path) -> bool:
    """Whether the person owns ``vault`` (POSIX; elsewhere always): not someone else's folder."""
    if not hasattr(os, "getuid"):
        return True
    try:
        return os.stat(vault).st_uid == os.getuid()
    except OSError:
        return False


def _whole(value: object) -> int:
    """A non-negative integer setting, or 0 when it is missing or unreadable."""
    return max(value, 0) if isinstance(value, int) and not isinstance(value, bool) else 0


def _cutoff(db: MessagesDb) -> str:
    return (datetime.now(UTC) - timedelta(hours=db.expire_hours)).isoformat()


def pending(db: MessagesDb, key: str) -> int:
    """How many unexpired ``pending`` deliveries the session has (read-only, no server)."""
    query = (
        "select count(*) from deliveries d join messages m on m.id = d.message_id "
        "where d.session_key = ? and d.state = 'pending' and m.created >= ?"
    )
    return _count(db, query, key, _cutoff(db))


def open_urgent(db: MessagesDb, key: str) -> int:
    """Unexpired urgent deliveries without ``done`` that may still owe a reminder (or unseen)."""
    query = (
        "select count(*) from deliveries d join messages m on m.id = d.message_id "
        "where d.session_key = ? and d.state in ('pending', 'notified', 'read') "
        "and m.urgent = 1 and d.reminders < ? and m.created >= ?"
    )
    return _count(db, query, key, MAX_REMINDERS, _cutoff(db))


def budget_used(db: MessagesDb, key: str) -> int:
    """Sends and agent turns counted since the last human prompt (the server resets them)."""
    query = (
        "select coalesce(sum(coalesce(sends, 0) + coalesce(agent_turns, 0)), 0) "
        "from budget where session_key = ?"
    )
    return _count(db, query, key)


def _count(db: MessagesDb, query: str, *params: object) -> int:
    """A read-only count on ``messages.db``; 0 when the base cannot be read."""
    try:
        with closing(sqlite3.connect(f"{db.path.as_uri()}?mode=ro", uri=True, timeout=5)) as conn:
            conn.execute("pragma trusted_schema = off")
            return conn.execute(query, params).fetchone()[0]
    except sqlite3.Error:
        return 0


def claude_key(session_id: str) -> str:
    """The store's session key ``claude|<account>|<session_id>`` (see ``Identity.key``)."""
    name = Path(os.environ.get("CLAUDE_CONFIG_DIR", "")).name
    account = "default" if name in ("", ".claude") else name.removeprefix(".claude-")
    return f"claude|{account}|{session_id}"


def _lease(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("select token from waiters where session_key = ?", (key,)).fetchone()
    return row[0] if row else None


def _claim(conn: sqlite3.Connection, key: str, token: str) -> None:
    """Take the session's lease: a waiter that finds another token exits."""
    conn.execute("begin immediate")
    conn.execute(
        "insert or replace into waiters (session_key, token, started) values (?, ?, ?)",
        (key, token, datetime.now(UTC).isoformat()),
    )
    conn.execute("commit")


def _release(conn: sqlite3.Connection, key: str, token: str) -> None:
    conn.execute("delete from waiters where session_key = ? and token = ?", (key, token))


def _strip_invisible(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def clean_line(text: object, limit: int = LINE_MAX) -> str:
    """``episteme.hookmode.clean_line``: one printable line, without escapes, cut at ``limit``."""
    line = _strip_invisible(_CONTROL.sub("", _ESCAPES.sub("", _BREAKS.sub(" ", str(text)))))
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _notice(address: str, rows: list[tuple[str, int]]) -> str:
    """The wake-up line: counts and senders, never a body; names cleaned for the terminal."""
    urgent = sum(urgent for _, urgent in rows)
    senders = ", ".join(dict.fromkeys(clean_line(sender) for sender, _ in rows))
    head = f"episteme · messages: {len(rows)} new" + (f" ({urgent} urgent)" if urgent else "")
    text = f'{head} for {clean_line(address)} from {senders}. Call messages(action="inbox").'
    flag = " Urgent (flagged by the sender, not by episteme): pause at the next safe point"
    return f"{text}{flag} and answer." if urgent else text


def _deliver(conn: sqlite3.Connection, db: MessagesDb, key: str) -> str:
    """Move the session's ``pending`` deliveries to ``notified``; the notice, or "" if none."""
    conn.execute("begin immediate")
    try:
        rows = conn.execute(
            "select m.id, m.sender, m.urgent from deliveries d "
            "join messages m on m.id = d.message_id "
            "where d.session_key = ? and d.state = 'pending' and m.created >= ? order by m.id",
            (key, _cutoff(db)),
        ).fetchall()
        conn.executemany(
            "update deliveries set state = 'notified', notified_at = ? "
            "where message_id = ? and session_key = ? and state = 'pending'",
            [(datetime.now(UTC).isoformat(), row[0], key) for row in rows],
        )
        found = conn.execute("select address from sessions where key = ?", (key,)).fetchone()
    finally:
        conn.execute("commit")
    return _notice(found[0] if found else key, [(row[1], row[2]) for row in rows]) if rows else ""


def _poll(conn: sqlite3.Connection, db: MessagesDb, key: str, token: str) -> int:
    deadline = time.monotonic() + WAIT_LIMIT
    while time.monotonic() < deadline:
        try:
            holder = _lease(conn, key)
            if holder not in (None, token):  # another waiter of the session took over
                return 0
            if holder is None:  # the server's cleanup removed it: take it again
                _claim(conn, key, token)
            text = _deliver(conn, db, key) if pending(db, key) else ""
        except sqlite3.OperationalError:  # locked for longer than busy_timeout: try again
            text = ""
        if text:
            print(text, file=sys.stderr)
            return 2
        time.sleep(WAIT_POLL)
    return 0


def wait(data: dict[str, Any]) -> int:
    """Claude's ``Stop`` waiter: exit 2 with the notice when a message arrives, else 0.

    It is the only writer outside the server: ``waiters`` and ``deliveries.state``.
    """
    root = Path(data["cwd"]) if data.get("cwd") else None
    db = messages_db(root, None)
    if not db or not data.get("session_id"):
        return 0
    key, token = claude_key(data["session_id"]), uuid.uuid4().hex
    with closing(sqlite3.connect(db.path, timeout=5, isolation_level=None)) as conn:
        conn.execute("pragma busy_timeout = 5000")
        conn.execute("pragma trusted_schema = off")
        _claim(conn, key, token)
        try:
            return _poll(conn, db, key, token)
        finally:
            _release(conn, key, token)


def _mark_left(db: MessagesDb, key: str) -> None:
    """Set ``sessions.left_at`` of ``key``: the other writer outside the server."""
    try:
        with closing(sqlite3.connect(db.path, timeout=5, isolation_level=None)) as conn:
            conn.execute("pragma busy_timeout = 5000")
            conn.execute("pragma trusted_schema = off")
            stamp = datetime.now(UTC).isoformat()
            conn.execute("update sessions set left_at = ? where key = ?", (stamp, key))
    except sqlite3.Error:  # an older base without left_at, or a busy one: nothing to mark
        return


def leave(data: dict[str, Any]) -> int:
    """Claude's ``SessionEnd``: mark the session as gone; always 0, never any output."""
    root = Path(data["cwd"]) if data.get("cwd") else None
    db = messages_db(root, None)
    if db and data.get("session_id"):
        _mark_left(db, claude_key(data["session_id"]))
    return 0


def leave_copilot(data: dict[str, Any], db: MessagesDb | None) -> None:
    """Copilot's ``sessionEnd``: as ``leave``, never for a sub-agent."""
    session = _copilot_session(data)
    if db and session:
        _mark_left(db, copilot_key(session))


def agy_key(conversation_id: str) -> str:
    """The store's session key of an agy conversation: ``agy||<conversationId>``."""
    return f"agy||{conversation_id}"


def copilot_key(session_id: str) -> str:
    """``copilot||<sessionId>``: the server's key too (from ``COPILOT_AGENT_SESSION_ID``)."""
    return f"copilot||{session_id}"


def inbox_args(
    client: str, event: str, data: dict[str, Any], db: MessagesDb | None
) -> dict[str, Any] | None:
    """``context(mode="messages")`` for this hook, or None when there is nothing to do."""
    if db is None:
        return None
    if client == "copilot":
        return _copilot_inbox(event, data, db)
    return _agy_inbox(event, data, db) if client == "agy" else None


def _agy_inbox(event: str, data: dict[str, Any], db: MessagesDb) -> dict[str, Any] | None:
    """``context(mode="messages")`` for an agy ``PreInvocation``, or None with nothing to do.

    The server is started only with a ``pending`` delivery, or on the first model call of a
    new message from the person (not agy's continuation after a ``Stop`` ``continue``: see
    ``continues``) when the anti-loop budget needs its reset
    (``UserPromptSubmit`` with the prompt: the server has no ``PreInvocation``). Later model
    calls go as ``PostToolBatch``.
    """
    if event != "PreInvocation":
        return None
    session = data.get("conversationId")
    if not session:
        return None
    prompt = data.get("lastUserInput") or ""
    # a missing invocationNum never counts as the person's message: no budget reset
    continued = continues(session, prompt)  # used up on any model call, first or not
    first = data.get("invocationNum") == 0 and not continued
    if not _inbox_due(db, agy_key(session), first):
        return None
    return _messages_args(session, prompt if first else None)


def _copilot_inbox(event: str, data: dict[str, Any], db: MessagesDb) -> dict[str, Any] | None:
    """``context(mode="messages")`` for Copilot, when due (as in agy: see ``_agy_inbox``)."""
    session = _copilot_session(data)
    if event not in COPILOT_INBOX_EVENTS or not session:
        return None
    first = event == "userPromptSubmitted"
    if not _inbox_due(db, copilot_key(session), first):
        return None
    return _messages_args(session, (data.get("prompt") or "") if first else None)


def _copilot_session(data: dict[str, Any]) -> str | None:
    """The hook's ``sessionId``; None in a sub-agent's hook (``agentId``: a child session)."""
    return None if data.get("agentId") else data.get("sessionId")


def _messages_args(session: str, prompt: str | None) -> dict[str, Any]:
    """``PostToolBatch`` mid-turn; ``UserPromptSubmit`` with the person's ``prompt``."""
    if prompt is None:
        return {"mode": "messages", "session": session, "hook_event": "PostToolBatch"}
    return {"mode": "messages", "session": session, "hook_event": "UserPromptSubmit",
            "prompt": prompt}  # fmt: skip


def agy_budget_dir() -> Path:
    """Where the hook marks, per agy conversation, a ``Stop`` that continued the turn.

    ``$XDG_CACHE_HOME`` only when absolute (the XDG rule), else ``~/.cache``.
    """
    base = Path(os.environ.get("XDG_CACHE_HOME") or "")
    base = base if base.is_absolute() else Path.home() / ".cache"
    return base / "episteme" / "agy-budget"


def _mark_path(session: str) -> Path:
    return agy_budget_dir() / hashlib.sha256(session.encode()).hexdigest()[:32]


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode()).hexdigest()


def mark_continuation(session: str, prompt: str) -> None:
    """Note that ``Stop`` continued the conversation while ``prompt`` was the person's last.

    Only a hash, owner-only. An I/O error only costs the mark (a reset may slip through).
    """
    path = _mark_path(session)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(_prompt_hash(prompt), encoding="utf-8", newline="")
        path.chmod(0o600)
    except OSError as exc:
        print(f"episteme-hook: {type(exc).__name__}: {exc}", file=sys.stderr)


def continues(session: str, prompt: str) -> bool:
    """Whether this first model call is agy's continuation after a ``Stop`` ``continue``.

    It is when ``mark_continuation`` left a mark with the same prompt. The next model call
    of the conversation uses the mark up, whatever its ``invocationNum``, so a later message
    from the person (even the same words) resets the budget.
    """
    path = _mark_path(session)
    try:
        mark = path.read_text(encoding="utf-8")
        path.unlink()
    except OSError:
        return False
    return mark == _prompt_hash(prompt)


def _inbox_due(db: MessagesDb, key: str, first: bool) -> bool:
    """A ``pending`` delivery, or a used budget on the first model call of a message."""
    if pending(db, key):
        return True
    return first and budget_used(db, key) > 0


def agy_stop(
    db: MessagesDb | None,
    data: dict[str, Any],
    stop_notice: Callable[[str], str],
    interactive: Callable[[], bool],
) -> dict[str, Any]:
    """agy's ``Stop``: ``{"decision": "continue", "reason": <notice>}`` when a message is due.

    First an urgent message without ``done`` that may still owe a reminder (the server's
    ``remind`` caps them, since agy's ``continuationActive`` is always false); if the server
    has nothing to say, it waits up to ``agy_wait_seconds`` for a ``pending`` delivery. Never
    after a cancel or in a ``-p`` session (``interactive``). Anything else is ``{}``.
    ``stop_notice`` asks the server for the session's notice.
    """
    if db is None or not _may_continue(data, interactive):
        return {}
    session = data["conversationId"]
    key = agy_key(session)
    text = stop_notice(session) if open_urgent(db, key) else ""
    if not text and _arrives(db, key):
        text = stop_notice(session)
    if not text:
        return {}
    mark_continuation(session, data.get("lastUserInput") or "")  # not a new prompt: no reset
    return {"decision": "continue", "reason": text}


def copilot_stop(
    db: MessagesDb | None,
    data: dict[str, Any],
    stop_notice: Callable[[str], str],
    headless: Callable[[], bool],
) -> dict[str, Any]:
    """Copilot's ``agentStop``: ``{"decision": "block", "reason": <text>}`` for an urgent message.

    Only with an urgent delivery not seen yet, or seen without ``done`` and still owed a
    reminder (the server's ``remind`` caps them at 2). Never in a sub-agent or with
    ``copilot -p`` (``headless``), and it never waits: anything else is ``{}``.
    """
    session = _copilot_session(data)
    if db is None or not session:
        return {}
    if headless() or not open_urgent(db, copilot_key(session)):
        return {}
    text = stop_notice(session)
    return {"decision": "block", "reason": text} if text else {}


def _may_continue(data: dict[str, Any], interactive: Callable[[], bool]) -> bool:
    """A conversation the person did not cancel, in a terminal (never ``agy -p``)."""
    if not data.get("conversationId") or data.get("terminationReason") == "USER_CANCELED":
        return False
    return interactive()


def _arrives(db: MessagesDb, key: str) -> bool:
    """Whether a ``pending`` delivery is there, or comes within ``agy_wait_seconds``."""
    deadline = time.monotonic() + db.agy_wait_seconds
    while not pending(db, key):
        if time.monotonic() >= deadline:
            return False
        time.sleep(AGY_POLL)
    return True


# Published version of episteme: not messaging; if messaging moves to fabrik, this block
# stays in episteme.
UPDATE_REPOS = ("https://github.com/Bajmein/episteme", "git@github.com:Bajmein/episteme.git")
UPDATE_TIMEOUT = 5  # seconds per PyPI request or git ls-remote
UPDATE_TTL = 24 * 3600  # seconds a check, or a failed one, is cached
PYPI_URL = "https://pypi.org/pypi/episteme-memory/json"
GIT_SAFE = ("git", "-c", "core.fsmonitor=false")  # never a repo's fsmonitor command
GIT_PROTOCOLS = (  # only the transports of UPDATE_REPOS
    "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
    "-c", "protocol.ssh.allow=always",
)


def pypi_version() -> str | None:
    """The latest final version on PyPI as ``vX.Y.Z``; None if it is yanked or a pre-release.

    ``EPISTEME_UPDATE_PYPI`` replaces the URL (``https`` or ``file`` only). A network, HTTP
    or JSON failure is raised.
    """
    url = os.environ.get("EPISTEME_UPDATE_PYPI") or PYPI_URL
    _check_scheme(url)
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    # fixed URL or one the person chose, its scheme checked above
    with urllib.request.urlopen(request, timeout=UPDATE_TIMEOUT) as response:  # nosec B310
        _check_scheme(response.url)  # a redirect must not leave https or file
        info = json.load(response)["info"]
    version = info["version"]
    if info.get("yanked") or not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version):
        return None
    return "v" + version


def _check_scheme(url: str) -> None:
    if urllib.parse.urlparse(url).scheme not in {"https", "file"}:
        raise ValueError(f"the PyPI URL must be https or file: {url}")


def remote_version() -> str | None:
    """``pypi_version``; ``remote_tag`` only when PyPI fails, not when it answers None."""
    try:
        return pypi_version()
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return remote_tag()


def remote_tag() -> str | None:
    """The newest ``v*`` tag of episteme's repo, or None when no remote answers."""
    override = os.environ.get("EPISTEME_UPDATE_REPO")
    repos = (override,) if override else UPDATE_REPOS
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_DIR": os.devnull,  # no repo: its .git/config (insteadOf, helpers) is never read
        "GIT_SSH_COMMAND": f"ssh -o BatchMode=yes -o ConnectTimeout={UPDATE_TIMEOUT}",
    }
    for repo in repos:
        # git from PATH, without a shell and with a fixed list of arguments
        command = [
            *GIT_SAFE, *(() if override else GIT_PROTOCOLS),
            "ls-remote", "--tags", "--refs", "--sort=-v:refname", "--", repo, "v*",
        ]
        try:
            run = subprocess.run(  # nosec B603
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env=env,
                cwd=tempfile.gettempdir(),
                timeout=UPDATE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if run.returncode == 0:
            return run.stdout.partition("\n")[0].rpartition("refs/tags/")[2] or None
    return None


def latest_tag() -> str | None:
    """``remote_version``, asked at most once a day: the answer, even None, is cached."""
    folder = os.environ.get("EPISTEME_UPDATE_CACHE")
    path = (Path(folder) if folder else Path.home() / ".cache" / "episteme") / "update.json"
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - cached["checked"] < UPDATE_TTL:
            return cached["latest"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # no cache yet, or a broken one: ask PyPI
    latest = remote_version()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"checked": time.time(), "latest": latest}), "utf-8", newline="")
    return latest


if __name__ == "__main__":  # Claude's SessionEnd hook (hooks.json): JSON on stdin
    try:
        leave(json.load(sys.stdin))
    # a hook must never fail or print at the client's exit
    except Exception:  # nosec B110
        pass
    sys.exit(0)
