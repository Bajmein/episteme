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
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from typing import Any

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--client", choices=sorted(CLIENTS), required=True)
    parser.add_argument("--event", default="")
    opts = parser.parse_args()
    out: dict[str, Any] = {}
    notice = ""
    try:
        out, notice = run(opts.client, opts.event, json.load(sys.stdin))
    except Exception as exc:  # a broken hook must not stop the client
        print(f"episteme-hook: {type(exc).__name__}: {exc}", file=sys.stderr)
    print(render(opts.client, out, notice))


if __name__ == "__main__":
    main()
