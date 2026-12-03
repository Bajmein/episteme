#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["mcp>=2.3,<3"]
# ///
"""Hook for agy, Copilot CLI and Claude Code: episteme's context and a newer-release notice.

Neither client has ``mcp_tool`` hooks, so this ``command`` hook starts the project's
episteme server (the command and args of ``.agents/mcp_config.json`` for agy, of
``.github/mcp.json`` for Copilot), calls ``context`` and prints the text in the client's
format.

- Session start: the welcome (``context(mode="welcome")``).
- Each user message (agy: only its first model call): the memories that match it
  (``context(mode="task")``). Every hook is a new process, so ``welcome`` with a prompt
  would repeat the welcome.

At session start it also tells the person when a newer release is out: the last ``v*`` tag
of the repo (``git ls-remote``, https and then ssh, cached a day in
``~/.cache/episteme/update.json``) against the installed version. Copilot shows it as a
``progress`` line, agy as an ``errorMessage`` step (only interactive: never with ``-p``),
and Claude Code (``--client claude``, registered by the plugin's ``hooks.json``) as a
green ``systemMessage``; with ``claude`` the server is not started. The hint after the
notice comes from ``EPISTEME_UPDATE_HINT``.

With ``claude`` it also brings the open project's episteme config up to date with the
plugin (``episteme-sync.py`` next to it: hook copies, templates, settings), files only, and
adds a line to the same ``systemMessage`` when something changed. A failed sync only goes to
stderr.

With ``--client claude --wait`` it is the ``Stop`` waiter of the plugin's ``hooks.json``
(``asyncRewake``): while ``[messages]`` is on it holds a lease in ``messages.db``, and when a
delivery is ``pending`` it marks it ``notified`` and exits 2 with the notice on stderr, which
wakes the idle model. It is the only writer outside the server, and only in ``waiters`` and
``deliveries.state``. A second waiter of the same session makes the first exit 0.

With ``--client agy`` and ``[messages]`` on, it also delivers messages between agents:
each ``PreInvocation`` checks ``messages.db`` read-only and starts the server only when a
delivery is ``pending`` (or the first model call of a message must reset the anti-loop
budget); the notice goes in with the context and as an ``errorMessage`` step for the person.
agy's ``Stop`` answers ``{"decision": "continue", "reason": <notice>}`` when a message is
``pending`` or an urgent one has no ``done`` yet (at most 2 reminders each, counted by the
server), waiting up to ``agy_wait_seconds`` for one; never after a cancel or with ``-p``.

With ``--client copilot`` and ``[messages]`` on, ``userPromptSubmitted`` and ``postToolUse``
deliver the same way (read-only check first), with the full bodies as ``additionalContext``.
``agentStop`` answers ``{"decision": "block", "reason": <text>}`` only for an urgent message
not seen yet or without ``done`` (at most 2 reminders each, counted by the server); never in
a sub-agent or with ``copilot -p``, and it never waits.

Usage: ``episteme-hook.py --client agy|claude|copilot --event <event>``, with the hook's
JSON on stdin. It never blocks the client: on any failure it prints ``{}`` and one line on
stderr. ``/episteme:agy`` and ``/episteme:copilot`` copy it into each project.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess  # nosec B404
import sys
import time
import tomllib
import uuid
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult, Implementation

TIMEOUT = 20  # seconds; the hook has 30 in its config
TASK_BUDGET = 800  # tokens of the per-message context
MIN_PROMPT = 15  # a «yes» or a «go on» is not worth a search
TASK_CHARS = 500  # of the message, sent as the task
CONFIG = {"agy": ".agents/mcp_config.json", "copilot": ".github/mcp.json"}
WELCOME_EVENTS = {"SessionStart", "sessionStart"}
TASK_EVENTS = {"PreInvocation", "userPromptSubmitted"}
CLIENTS = (*CONFIG, "claude")
UPDATE_REPOS = ("https://github.com/Bajmein/episteme", "git@github.com:Bajmein/episteme.git")
UPDATE_TIMEOUT = 5  # seconds per git ls-remote
UPDATE_TTL = 24 * 3600  # seconds a check, or a failed one, is cached
DEFAULT_HINT = "mira «Actualizar episteme» en /episteme:setup"
AGY_HEADLESS = {"-p", "--print", "--prompt", "acp"}  # agy flags without a terminal
AGY_HEADLESS_PREFIXES = ("--print=", "--prompt=")
COPILOT_HEADLESS = {"-p", "--prompt"}  # copilot flags of a prompt run without a terminal
COPILOT_HEADLESS_PREFIXES = ("--prompt=",)
COPILOT_INBOX_EVENTS = {"userPromptSubmitted", "postToolUse"}
STOP_EVENTS = {"agy": "Stop", "copilot": "agentStop"}
ANCESTORS = 8  # processes walked up looking for agy
NOTICE_STYLE = "\x1b[1;32m"
NOTICE_RESET = "\x1b[0m"
DEFAULT_EXPIRE_HOURS = 24  # as [messages] expire_hours
WAIT_POLL = 2  # seconds between the waiter's lease checks
WAIT_LIMIT = 3 * 3600 + 55 * 60  # the waiter's hook has 4 h (14400 s) in hooks.json
MAX_AGY_WAIT = 840  # as [messages] agy_wait_seconds; agy's Stop hook has 900 s
AGY_POLL = 1  # seconds between the agy Stop's checks for a new message
MAX_REMINDERS = 2  # as messages.store.MAX_REMINDERS: Stop reminders per urgent delivery


def project_root(client: str, data: dict[str, Any]) -> Path | None:
    """The project folder: agy's first workspace, or Copilot's project dir or cwd."""
    if client == "agy":
        paths = data.get("workspacePaths") or []
        return Path(paths[0]) if paths else None
    root = os.environ.get("COPILOT_PROJECT_DIR") or data.get("cwd")
    return Path(root) if root else None


def server_params(client: str, root: Path) -> StdioServerParameters | None:
    """The episteme server of the project's MCP config, or None if there is none."""
    path = root / CONFIG[client]
    if not path.is_file():
        return None
    server = json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}).get("episteme")
    if not server:
        return None
    # The full environment: agy's `uv run episteme` needs the user's PATH, and the cwd.
    # NO_COLOR: the messages notice for the person goes into a step, not a terminal.
    env = {**os.environ, "NO_COLOR": "1"}
    return StdioServerParameters(
        command=server["command"], args=server.get("args", []), cwd=root, env=env
    )


def user_prompt(client: str, data: dict[str, Any]) -> str:
    """The user's message without a leading /command."""
    prompt = (data.get("lastUserInput" if client == "agy" else "prompt") or "").strip()
    if prompt.startswith("/"):  # «/plan revisa…»: drop the command
        prompt = prompt.partition(" ")[2].strip()
    return prompt


def arguments(client: str, event: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """The arguments of ``context`` for this event, or None when there is nothing to call."""
    session = data.get("conversationId" if client == "agy" else "sessionId")
    if event in WELCOME_EVENTS:
        return {"mode": "welcome", "session": session}
    if event not in TASK_EVENTS or data.get("invocationNum", 0) != 0:
        return None
    prompt = user_prompt(client, data)
    if len(prompt) < MIN_PROMPT:
        return None
    return {
        "mode": "task",
        "task": prompt[:TASK_CHARS],
        "budget_tokens": TASK_BUDGET,
        "session": session,
    }


async def call_context(
    client: str, params: StdioServerParameters, calls: list[dict[str, Any]]
) -> tuple[list[str], str]:
    """Call ``context`` once per argument set, in one server start: the raw texts and its version.

    The client name carries the client (``episteme-hook-agy``), which the server reads to
    tell agy and Copilot from Claude in ``context(mode="messages")``. A call that fails gives
    ``""`` and a line on stderr, so it does not cost the others their answer.
    """
    info = Implementation(name=f"episteme-hook-{client}", version="1")
    with open(os.devnull, "w", encoding="utf-8") as errlog:  # server notices, not errors
        async with (
            stdio_client(params, errlog=errlog) as (read, write),
            ClientSession(read, write, client_info=info) as session,
        ):
            init = await session.initialize()
            results = [await session.call_tool("context", args) for args in calls]
    return [_result_text(result) for result in results], init.server_info.version


def _result_text(result: CallToolResult) -> str:
    """The text of a ``context`` answer; ``""`` with a line on stderr when it is an error."""
    if result.is_error:
        print(f"episteme-hook: {str(result.content)[:300]}", file=sys.stderr)
        return ""
    return getattr(result.content[0], "text", "") if result.content else ""


def context_text(args: dict[str, Any], raw: str) -> str:
    """The text of a ``welcome`` or ``task`` answer, empty when it found nothing."""
    if not raw.strip():  # the call failed: nothing to add
        return ""
    payload = json.loads(raw)
    found = payload.get("entries") or args["mode"] == "welcome"
    return payload.get("text", "") if found else ""


def message_reply(raw: str) -> tuple[str, str]:
    """``(notice for the model, line for the person)`` of a ``context(mode="messages")`` answer.

    The server answers in Claude's hook format (``hookSpecificOutput.additionalContext`` and
    ``systemMessage``), or ``""`` when there is nothing to say.
    """
    if not raw.strip():
        return "", ""
    out = json.loads(raw)
    text = (out.get("hookSpecificOutput") or {}).get("additionalContext", "")
    return text, out.get("systemMessage", "")


def remote_tag() -> str | None:
    """The newest ``v*`` tag of episteme's repo, or None when no remote answers."""
    override = os.environ.get("EPISTEME_UPDATE_REPO")
    repos = (override,) if override else UPDATE_REPOS
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_SSH_COMMAND": f"ssh -o BatchMode=yes -o ConnectTimeout={UPDATE_TIMEOUT}",
    }
    for repo in repos:
        # git from PATH, without a shell and with a fixed list of arguments
        command = ["git", "ls-remote", "--tags", "--refs", "--sort=-v:refname", repo, "v*"]
        try:
            run = subprocess.run(  # nosec B603
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env=env,
                timeout=UPDATE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if run.returncode == 0:
            return run.stdout.partition("\n")[0].rpartition("refs/tags/")[2] or None
    return None


def latest_tag() -> str | None:
    """``remote_tag``, asked at most once a day: the answer, even None, is cached."""
    folder = os.environ.get("EPISTEME_UPDATE_CACHE")
    path = (Path(folder) if folder else Path.home() / ".cache" / "episteme") / "update.json"
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - cached["checked"] < UPDATE_TTL:
            return cached["latest"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # no cache yet, or a broken one: ask the repo
    latest = remote_tag()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"checked": time.time(), "latest": latest}), "utf-8", newline="")
    return latest


def newer(installed: str, latest: str) -> bool:
    """Whether ``latest`` is a higher ``X.Y.Z`` than ``installed``; False if one is unreadable."""
    try:
        return _numbers(latest) > _numbers(installed)
    except ValueError:
        return False


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.removeprefix("v").split("."))


def update_notice(installed: str) -> str:
    """The newer-release notice for the person, or "" when up to date or the check failed."""
    try:
        latest = latest_tag()
    except Exception:  # a failed check only costs the notice
        return ""
    if not latest or not newer(installed, latest):
        return ""
    hint = os.environ.get("EPISTEME_UPDATE_HINT") or DEFAULT_HINT
    return f"episteme {latest} disponible (tienes v{installed.removeprefix('v')}): {hint}"


def agy_interactive() -> bool:
    """Whether an ``agy`` above this process runs in a terminal: no ``-p``, ``--print`` or ``acp``.

    agy sends the same hook input either way, so the only sign is its command line, read
    from ``/proc``. Without ``/proc`` (not Linux) or without an ``agy`` above, it is False.
    """
    for argv in _ancestors():
        if Path(argv[0]).name == "agy":
            return not _headless(argv[1:], AGY_HEADLESS, AGY_HEADLESS_PREFIXES)
    return False


def copilot_headless() -> bool:
    """Whether any ``copilot`` above this process (from ``/proc``) runs with ``-p``.

    ``copilot`` is the program or, under an interpreter (``node …/copilot`` from npm), its
    first argument; the flags are what follows it.
    """
    for argv in _ancestors():
        names = [Path(arg).name for arg in argv[:2]]
        if "copilot" in names:
            flags = argv[names.index("copilot") + 1 :]
            if _headless(flags, COPILOT_HEADLESS, COPILOT_HEADLESS_PREFIXES):
                return True
    return False


def claude_headless() -> bool:
    """Whether this hook runs under ``claude -p`` or the Agent SDK: no one to wake there.

    Claude Code sets ``CLAUDE_CODE_ENTRYPOINT`` to ``sdk-cli`` (``-p``), ``sdk-ts`` or
    ``sdk-py``, and to ``cli`` in a terminal (checked in a ``Stop`` hook, 2.1.335).
    """
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk")


def _headless(flags: list[str], exact: set[str], prefixes: tuple[str, ...]) -> bool:
    return any(flag in exact or flag.startswith(prefixes) for flag in flags)


def _ancestors() -> Iterator[list[str]]:
    """The command lines of up to ``ANCESTORS`` processes above this one, from ``/proc``."""
    pid = os.getppid()
    for _ in range(ANCESTORS):
        try:
            argv, pid = _process(pid)
        except OSError:
            return
        yield argv
        if pid <= 1:
            return


def _process(pid: int) -> tuple[list[str], int]:
    """The command line and the parent's pid of a process, from ``/proc``."""
    proc = Path("/proc") / str(pid)
    argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
    parent = re.search(r"^PPid:\s*(\d+)", (proc / "status").read_text(encoding="utf-8"), re.M)
    return argv, int(parent.group(1)) if parent else 0


def output(client: str, text: str) -> dict[str, Any]:
    """The hook's answer in the client's format."""
    if client == "agy":  # agy wants a nested object: {"systemMessage": {"systemMessage": …}}
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return {"additionalContext": text}


def plugin_version() -> str:
    """The version of the plugin this script ships in (``.claude-plugin/plugin.json``)."""
    manifest = Path(__file__).resolve().parents[1] / ".claude-plugin" / "plugin.json"
    return json.loads(manifest.read_text(encoding="utf-8"))["version"]


def project_sync(data: dict[str, Any]) -> str:
    """Sync the session's project (``cwd``) with the plugin: a line for the person, or ""."""
    if not data.get("cwd"):
        return ""
    try:
        path = Path(__file__).resolve().with_name("episteme-sync.py")
        spec = importlib.util.spec_from_file_location("episteme_sync", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"no se pudo cargar {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # dataclasses look their module up there
        spec.loader.exec_module(module)
        report = module.sync_project(Path(data["cwd"]))
    except Exception as exc:  # a failed sync must not cost the session its notice
        print(f"episteme-sync: {type(exc).__name__}: {exc}", file=sys.stderr)
        return ""
    if not report.changed:
        return ""
    root = Path(data["cwd"]).resolve()
    names = [_relative(line, root) for line in report.lines if not line.startswith("aviso")]
    files = "1 archivo" if report.changed == 1 else f"{report.changed} archivos"
    return f"episteme puso al día {files} de este proyecto: {', '.join(names)}"


def _relative(line: str, root: Path) -> str:
    """``actualizado /abs/.agents/x`` → ``.agents/x``."""
    path = Path(line.partition(" ")[2])
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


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


def _registered_args(client: str, root: Path | None) -> list[str]:
    """The arguments of the project's registered ``episteme`` server, or ``[]``."""
    if root is None:
        return []
    for source in _registrations(client, root):
        server = (source.get("mcpServers") or {}).get("episteme")
        if server:
            return [str(arg) for arg in server.get("args", [])]
    return []


def _registrations(client: str, root: Path) -> tuple[dict[str, Any], ...]:
    """Config files that may register the server: agy's and Copilot's, or Claude's two."""
    if client != "claude":
        return (_read_json(root / CONFIG[client]),)
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"
    project = _read_json(config).get("projects", {}).get(str(root), {})
    return _read_json(root / ".mcp.json"), project


def _vault_from(args: list[str]) -> Path:
    """The vault like ``episteme.__main__.resolve_vault``: ``--vault``, the env, ``~/.episteme``."""
    for index, arg in enumerate(args):
        if arg == "--vault" and index + 1 < len(args):
            return Path(args[index + 1])
        if arg.startswith("--vault="):
            return Path(arg.partition("=")[2])
    return Path(os.environ.get("EPISTEME_VAULT") or Path.home() / ".episteme")


def messages_db(root: Path | None, client: str) -> MessagesDb | None:
    """The project's ``messages.db`` when ``[messages]`` is on and the base exists, else None."""
    vault = _vault_from(_registered_args(client, root))
    try:
        config = tomllib.loads((vault / "episteme.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    section = config.get("messages") or {}
    path = vault / ".index" / "messages.db"
    if section.get("enabled") is not True or not path.is_file():
        return None
    wait = min(_whole(section.get("agy_wait_seconds")), MAX_AGY_WAIT)
    expire = _whole(section.get("expire_hours")) or DEFAULT_EXPIRE_HOURS
    return MessagesDb(path, expire, wait)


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


def _notice(address: str, rows: list[tuple[str, int]]) -> str:
    """The wake-up line: counts and senders, never a body."""
    urgent = sum(urgent for _, urgent in rows)
    senders = ", ".join(dict.fromkeys(sender for sender, _ in rows))
    head = f"episteme · messages: {len(rows)} new" + (f" ({urgent} urgent)" if urgent else "")
    text = f'{head} for {address} from {senders}. Call messages(action="inbox").'
    return text + " Urgent: pause at the next safe point and answer." if urgent else text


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

    It returns 0 at once in a headless session (``claude_headless``): no one to wake there.
    It is the only writer outside the server: ``waiters`` and ``deliveries.state``.
    """
    if claude_headless():
        return 0
    root = Path(data["cwd"]) if data.get("cwd") else None
    db = messages_db(root, "claude")
    if not db or not data.get("session_id"):
        return 0
    key, token = claude_key(data["session_id"]), uuid.uuid4().hex
    with closing(sqlite3.connect(db.path, timeout=5, isolation_level=None)) as conn:
        conn.execute("pragma busy_timeout = 5000")
        _claim(conn, key, token)
        try:
            return _poll(conn, db, key, token)
        finally:
            _release(conn, key, token)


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
    params: StdioServerParameters, db: MessagesDb | None, data: dict[str, Any]
) -> dict[str, Any]:
    """agy's ``Stop``: ``{"decision": "continue", "reason": <notice>}`` when a message is due.

    First an urgent message without ``done`` that may still owe a reminder (the server's
    ``remind`` caps them, since agy's ``continuationActive`` is always false); if the server
    has nothing to say, it waits up to ``agy_wait_seconds`` for a ``pending`` delivery. Never
    after a cancel or in a ``-p`` session. Anything else is ``{}``.
    """
    if db is None or not _may_continue(data):
        return {}
    session = data["conversationId"]
    key = agy_key(session)
    text = _stop_notice("agy", params, session) if open_urgent(db, key) else ""
    if not text and _arrives(db, key):
        text = _stop_notice("agy", params, session)
    if not text:
        return {}
    mark_continuation(session, data.get("lastUserInput") or "")  # not a new prompt: no reset
    return {"decision": "continue", "reason": text}


def _stop_notice(client: str, params: StdioServerParameters, session: str) -> str:
    """The server's ``Stop`` notice for the session: a new message, a reminder, or ""."""
    args = {"mode": "messages", "session": session, "hook_event": "Stop"}
    (raw,), _ = asyncio.run(asyncio.wait_for(call_context(client, params, [args]), TIMEOUT))
    return message_reply(raw)[0]


def copilot_stop(
    params: StdioServerParameters, db: MessagesDb | None, data: dict[str, Any]
) -> dict[str, Any]:
    """Copilot's ``agentStop``: ``{"decision": "block", "reason": <text>}`` for an urgent message.

    Only with an urgent delivery not seen yet, or seen without ``done`` and still owed a
    reminder (the server's ``remind`` caps them at 2). Never in a sub-agent or with
    ``copilot -p``, and it never waits: anything else is ``{}``.
    """
    session = _copilot_session(data)
    if db is None or not session:
        return {}
    if copilot_headless() or not open_urgent(db, copilot_key(session)):
        return {}
    text = _stop_notice("copilot", params, session)
    return {"decision": "block", "reason": text} if text else {}


def _may_continue(data: dict[str, Any]) -> bool:
    """A conversation the person did not cancel, in a terminal (never ``agy -p``)."""
    if not data.get("conversationId") or data.get("terminationReason") == "USER_CANCELED":
        return False
    return agy_interactive()


def _arrives(db: MessagesDb, key: str) -> bool:
    """Whether a ``pending`` delivery is there, or comes within ``agy_wait_seconds``."""
    deadline = time.monotonic() + db.agy_wait_seconds
    while not pending(db, key):
        if time.monotonic() >= deadline:
            return False
        time.sleep(AGY_POLL)
    return True


def run(client: str, event: str, data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The hook's answer and the notice for the person ("" when there is none)."""
    if client == "claude":
        lines = (update_notice(plugin_version()), project_sync(data))
        return {}, "\n".join(line for line in lines if line)
    root = project_root(client, data)
    params = server_params(client, root) if root else None
    if not params:
        return {}, ""
    event = data.get("hookEventName") or event
    db = messages_db(root, client)
    if event == STOP_EVENTS[client]:  # agy's Stop or Copilot's agentStop
        return (agy_stop if client == "agy" else copilot_stop)(params, db, data), ""
    inbox = inbox_args(client, event, data, db)
    return _answer(client, params, arguments(client, event, data), inbox)


def _answer(
    client: str,
    params: StdioServerParameters,
    args: dict[str, Any] | None,
    inbox: dict[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    """Call ``context`` for the messages and for the hook's mode, in one server start.

    The messages go first: the server marks them ``notified`` as it answers, so a later
    failure of the other call must not lose their notice. A timeout after that call still
    loses it: the hook prints ``{}``, and the message waits in ``messages(action="inbox")``.
    The visible line goes out only where ``shows_notices`` allows it.
    """
    calls = [call for call in (inbox, args) if call]
    if not calls:
        return {}, ""
    raws, version = asyncio.run(asyncio.wait_for(call_context(client, params, calls), TIMEOUT))
    text, notice = _context_parts(client, args, raws[-1], version) if args else ("", "")
    if inbox:
        message, visible = message_reply(raws[0])
        visible = visible if shows_notices(client) else ""
        text, notice = _join("\n\n", text, message), _join("\n", notice, visible)
    return (output(client, text) if text else {}), notice


def _context_parts(
    client: str, args: dict[str, Any], raw: str, version: str
) -> tuple[str, str]:
    """The ``welcome`` or ``task`` text with its header, and the newer-release notice."""
    text = context_text(args, raw)
    wants_notice = args["mode"] == "welcome" and shows_notices(client)
    header = f"episteme · {args['mode']}\n{text}" if text else ""
    return header, update_notice(version) if wants_notice else ""


def shows_notices(client: str) -> bool:
    """Whether a line for the person may go out: in agy, only interactive.

    agy shows it as an ``errorMessage`` step, which under ``-p`` marks the turn as an error.
    """
    return client != "agy" or agy_interactive()


def _join(separator: str, *parts: str) -> str:
    return separator.join(part for part in parts if part)


def render(client: str, out: dict[str, Any], notice: str) -> str:
    """The hook's stdout: the answer, with the notice in the client's way of showing it."""
    if not notice:
        return json.dumps(out, ensure_ascii=False)
    if client == "claude":
        painted = notice if os.environ.get("NO_COLOR") else f"{NOTICE_STYLE}{notice}{NOTICE_RESET}"
        return json.dumps({"systemMessage": painted}, ensure_ascii=False)
    if client == "copilot":  # a display-only line before the answer
        progress = json.dumps({"type": "progress", "message": notice}, ensure_ascii=False)
        return f"{progress}\n{json.dumps(out, ensure_ascii=False)}"
    steps = [*out.get("injectSteps", []), {"errorMessage": {"userMessage": notice}}]
    return json.dumps({**out, "injectSteps": steps}, ensure_ascii=False)


def _wait_main() -> int:
    """The waiter's exit code; any failure is 0 with a line on stderr, never a false wake-up."""
    try:
        return wait(json.load(sys.stdin))
    except Exception as exc:  # a broken waiter must not wake or stop the session
        print(f"episteme-hook: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--client", choices=sorted(CLIENTS), required=True)
    parser.add_argument("--event", default="")
    parser.add_argument("--wait", action="store_true", help="Claude's Stop waiter (asyncRewake)")
    opts = parser.parse_args()
    if opts.wait:
        sys.exit(_wait_main())
    out: dict[str, Any] = {}
    notice = ""
    try:
        out, notice = run(opts.client, opts.event, json.load(sys.stdin))
    except Exception as exc:  # a broken hook must not stop the client
        print(f"episteme-hook: {type(exc).__name__}: {exc}", file=sys.stderr)
    print(render(opts.client, out, notice))


if __name__ == "__main__":
    main()
