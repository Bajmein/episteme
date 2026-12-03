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
``~/.cache/episteme/update.json``) against the installed version. Copilot gets it at the head of
the welcome's ``additionalContext`` (one JSON object: Copilot reads only the first), agy
as an ``errorMessage`` step (only interactive: never with ``-p``), both prefixed
``episteme · aviso:``,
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
stderr. The messages between agents live in ``episteme-messages.py`` next to it, loaded with
``importlib``; ``/episteme:agy`` and ``/episteme:copilot`` copy both into each project.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import importlib.util
import json
import os
import re
import subprocess  # nosec B404
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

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
STOP_EVENTS = {"agy": "Stop", "copilot": "agentStop"}
ANCESTORS = 8  # processes walked up looking for agy
NOTICE_STYLE = "\x1b[1;32m"
NOTICE_PREFIX = "episteme · aviso: "  # agy shows errorMessage in red: say it is not a failure
NOTICE_RESET = "\x1b[0m"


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
        report = sibling("episteme-sync.py", "episteme_sync").sync_project(Path(data["cwd"]))
    except Exception as exc:  # a failed sync must not cost the session its notice
        print(f"episteme-sync: {type(exc).__name__}: {exc}", file=sys.stderr)
        return ""
    if not report.changed:
        return ""
    root = Path(data["cwd"]).resolve()
    names = [_relative(line, root) for line in report.lines if not line.startswith("aviso")]
    files = "1 archivo" if report.changed == 1 else f"{report.changed} archivos"
    return f"episteme puso al día {files} de este proyecto: {', '.join(names)}"


def sibling(filename: str, name: str) -> ModuleType:
    """Load a module that sits next to this script (``python3 -I`` keeps it off ``sys.path``)."""
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no se pudo cargar {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[spec.name]  # a later call must not get a half-loaded module
        raise
    return module


def messages() -> ModuleType | None:
    """``episteme-messages.py``: the messages between agents (copied along with this script).

    None, with a line on stderr, when it is missing or broken: the welcome and the
    per-message context go on without messages.
    """
    try:
        return sibling("episteme-messages.py", "episteme_messages")
    except Exception as exc:
        print(f"episteme-hook: episteme-messages: {type(exc).__name__}: {exc}", file=sys.stderr)
        return None


def _relative(line: str, root: Path) -> str:
    """``actualizado /abs/.agents/x`` → ``.agents/x``."""
    path = Path(line.partition(" ")[2])
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def _stop_notice(client: str, params: StdioServerParameters, session: str) -> str:
    """The server's ``Stop`` notice for the session: a new message, a reminder, or ""."""
    args = {"mode": "messages", "session": session, "hook_event": "Stop"}
    (raw,), _ = asyncio.run(asyncio.wait_for(call_context(client, params, [args]), TIMEOUT))
    return message_reply(raw)[0]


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
    module = messages()
    if event == STOP_EVENTS[client]:  # agy's Stop or Copilot's agentStop
        return (_stop(module, client, params, data) if module else {}), ""
    inbox = _inbox(module, client, event, data)
    return _answer(client, params, arguments(client, event, data), inbox)


def _inbox(
    module: ModuleType | None, client: str, event: str, data: dict[str, Any]
) -> dict[str, Any] | None:
    """``context(mode="messages")`` for this hook, or None (also without the module)."""
    if module is None:
        return None
    db = module.messages_db(project_root(client, data), CONFIG[client])
    return module.inbox_args(client, event, data, db)


def _stop(
    module: ModuleType, client: str, params: StdioServerParameters, data: dict[str, Any]
) -> dict[str, Any]:
    """agy's ``Stop`` or Copilot's ``agentStop``, with the server's notice for the session."""
    db = module.messages_db(project_root(client, data), CONFIG[client])
    notice = functools.partial(_stop_notice, client, params)
    if client == "agy":
        return module.agy_stop(db, data, notice, agy_interactive)
    return module.copilot_stop(db, data, notice, copilot_headless)


def wait(data: dict[str, Any]) -> int:
    """Claude's ``Stop`` waiter (``episteme-messages.py``): exit 2 with the notice, else 0.

    It returns 0 at once in a headless session (``claude_headless``): no one to wake there.
    """
    module = None if claude_headless() else messages()
    return module.wait(data) if module else 0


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
        return json.dumps({**out, "systemMessage": painted}, ensure_ascii=False)
    if client == "copilot":
        return json.dumps(_copilot_answer(out, notice), ensure_ascii=False)
    steps = [*out.get("injectSteps", []), {"errorMessage": {"userMessage": NOTICE_PREFIX + notice}}]
    return json.dumps({**out, "injectSteps": steps}, ensure_ascii=False)


def _copilot_answer(out: dict[str, Any], notice: str) -> dict[str, Any]:
    """One JSON object: Copilot reads only the first, and drops a ``progress`` one's context.

    The notice rides at the head of the context when there is one; with no answer it is a
    display-only ``progress``; next to a ``block`` it is dropped so ``reason`` stays as is.
    """
    if context := out.get("additionalContext"):
        return {**out, "additionalContext": f"{NOTICE_PREFIX}{notice}\n{context}"}
    return out or {"type": "progress", "message": notice}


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
