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

Usage: ``episteme-hook.py --client agy|claude|copilot --event <event>``, with the hook's
JSON on stdin. It never blocks the client: on any failure it prints ``{}`` and one line on
stderr. ``/episteme:agy`` and ``/episteme:copilot`` copy it into each project.
"""

from __future__ import annotations

import argparse
import asyncio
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
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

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
ANCESTORS = 8  # processes walked up looking for agy
NOTICE_STYLE = "\x1b[1;32m"
NOTICE_RESET = "\x1b[0m"
DEFAULT_EXPIRE_HOURS = 24  # as [messages] expire_hours
WAIT_POLL = 2  # seconds between the waiter's lease checks
WAIT_LIMIT = 3 * 3600 + 55 * 60  # the waiter's hook has 4 h (14400 s) in hooks.json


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
    return StdioServerParameters(
        command=server["command"], args=server.get("args", []), cwd=root, env=dict(os.environ)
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


async def call_context(params: StdioServerParameters, args: dict[str, Any]) -> tuple[str, str]:
    """Call ``context`` once: its text (empty when it found nothing) and the server's version."""
    with open(os.devnull, "w", encoding="utf-8") as errlog:  # server notices, not errors
        async with (
            stdio_client(params, errlog=errlog) as (read, write),
            ClientSession(read, write) as session,
        ):
            init = await session.initialize()
            result = await session.call_tool("context", args)
    if result.is_error or not result.content:
        raise RuntimeError(str(result.content)[:300])
    payload = json.loads(getattr(result.content[0], "text", ""))
    found = payload.get("entries") or args["mode"] == "welcome"
    return (payload.get("text", "") if found else ""), init.server_info.version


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
    pid = os.getppid()
    for _ in range(ANCESTORS):
        try:
            argv, pid = _process(pid)
        except OSError:
            return False
        if Path(argv[0]).name == "agy":
            flags = argv[1:]
            return not any(f in AGY_HEADLESS or f.startswith(AGY_HEADLESS_PREFIXES) for f in flags)
        if pid <= 1:
            return False
    return False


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
    """An enabled ``[messages]`` vault: its ``messages.db`` and the expiry of unread deliveries."""

    path: Path
    expire_hours: int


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
    return MessagesDb(path, int(section.get("expire_hours", DEFAULT_EXPIRE_HOURS)))


def _cutoff(db: MessagesDb) -> str:
    return (datetime.now(UTC) - timedelta(hours=db.expire_hours)).isoformat()


def pending(db: MessagesDb, key: str) -> int:
    """How many unexpired ``pending`` deliveries the session has (read-only, no server)."""
    query = (
        "select count(*) from deliveries d join messages m on m.id = d.message_id "
        "where d.session_key = ? and d.state = 'pending' and m.created >= ?"
    )
    try:
        with closing(sqlite3.connect(f"{db.path.as_uri()}?mode=ro", uri=True, timeout=5)) as conn:
            return conn.execute(query, (key, _cutoff(db))).fetchone()[0]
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

    It is the only writer outside the server: ``waiters`` and ``deliveries.state``.
    """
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


def run(client: str, event: str, data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The hook's answer and the notice for the person ("" when there is none)."""
    if client == "claude":
        lines = (update_notice(plugin_version()), project_sync(data))
        return {}, "\n".join(line for line in lines if line)
    root = project_root(client, data)
    params = server_params(client, root) if root else None
    args = arguments(client, data.get("hookEventName") or event, data)
    if not params or not args:
        return {}, ""
    text, version = asyncio.run(asyncio.wait_for(call_context(params, args), TIMEOUT))
    out = output(client, f"episteme · {args['mode']}\n{text}") if text else {}
    wants_notice = args["mode"] == "welcome" and (client != "agy" or agy_interactive())
    return out, update_notice(version) if wants_notice else ""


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
