#!/usr/bin/env -S uv run --no-config --quiet --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Bring episteme up to the latest published version: server, Claude plugin and projects.

Run by the person (it is not a hook), with network:

1. The latest version comes from PyPI (``remote_version`` of ``episteme-messages.py``, no cache).
2. The ``episteme-memory`` tool of uv is reinstalled with ``==`` when it differs, unless a
   server of that tool is running (POSIX, ``pgrep``); the old git tool ``episteme`` goes first.
3. A ``.mcp.json`` under a ``--root`` that runs ``uvx episteme-memory==X.Y.Z`` with another
   version is only listed: it is never written.
4. With ``claude`` in PATH, the marketplace and both plugins are updated.
5. ``episteme-sync.py --global`` runs on every ``--root``.

``--check`` changes nothing. Standard library only; exit code 0.

Usage: ``episteme-update.py [--root <dir> ...] [--check]``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path
from types import ModuleType

PLUGIN = Path(__file__).resolve().parents[1]
PACKAGE = "episteme-memory"
OLD_TOOL = "episteme"  # installed from git up to v0.39.0
TIMEOUT = 600  # seconds per uv, pgrep or claude call
TOOL_LINE = re.compile(r"(\S+) v(\S+)")
PINNED = re.compile(re.escape(PACKAGE) + r"==(\S+)")


def sibling(filename: str, name: str) -> ModuleType:
    """Load a script that sits next to this one (``python -I`` keeps it off ``sys.path``)."""
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no se pudo cargar {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _sync() -> ModuleType:
    return sibling("episteme-sync.py", "episteme_sync")


def _command(*args: str) -> subprocess.CompletedProcess[str] | None:
    """Run uv, pgrep or claude by full path (never a shell); None if it fails."""
    try:  # the full path from shutil.which, without a shell
        return subprocess.run(  # nosec B603
            list(args),
            cwd=Path.home(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _output(*args: str) -> str:
    done = _command(*args)
    return done.stdout if done and done.returncode == 0 else ""


def _summary(done: subprocess.CompletedProcess[str] | None) -> str:
    """One line for a command's result."""
    if done is None:
        return "no se pudo ejecutar"
    lines = [line.strip() for line in (done.stdout + done.stderr).splitlines() if line.strip()]
    last = lines[-1] if lines else ""
    status = "ok" if done.returncode == 0 else f"error {done.returncode}"
    return f"{status}: {last}" if last else status


def uv_tools(uv: str) -> dict[str, str]:
    """``{tool: version}`` from ``uv tool list`` (versions without ``v``)."""
    tools = {}
    for line in _output(uv, "tool", "list").splitlines():
        if match := TOOL_LINE.fullmatch(line.strip()):
            tools[match[1]] = match[2]
    return tools


def live_servers(uv: str) -> list[str] | None:
    """Pids of running servers of episteme's uv tools (POSIX only); None if unknown."""
    pgrep = shutil.which("pgrep")
    tool_dir = _output(uv, "tool", "dir").strip()
    if not pgrep or not tool_dir:
        return None
    pattern = f"^{re.escape(tool_dir)}/({OLD_TOOL}|{PACKAGE})/bin/python"
    done = _command(pgrep, "-f", pattern)
    if done is None or done.returncode not in (0, 1):
        return None
    return done.stdout.split()


def _busy(uv: str, installed: str) -> str | None:
    """Why the server must not be touched now (fails closed); None when it is free."""
    if sys.platform == "win32":
        print("aviso: cierra las sesiones de episteme antes; en Windows no se comprueba")
        return None
    pids = live_servers(uv)
    if pids is None:
        print(f"servidor: v{installed}, no pude comprobar si hay servidores corriendo; no se toca")
        return "no se pudo comprobar si hay servidores corriendo"
    if pids:
        listed = ", ".join(pids)
        print(f"servidor: v{installed}, hay servidores corriendo (pid {listed}); no se toca")
        return "servidores corriendo"
    return None


def update_server(latest: str, check: bool) -> str | None:
    """Reinstall the uv tool when it lags; return why the server is not at ``latest``."""
    uv = shutil.which("uv")
    if not uv:
        print("servidor: uv no está en PATH")
        return "sin uv"
    tools = uv_tools(uv)
    installed = tools.get(PACKAGE)
    if installed is None:
        print(f"servidor: no hay tool de uv {PACKAGE} (¿registro uvx?)")
        return "sin tool de uv"
    if installed == latest:
        print(f"servidor: v{installed}, al día")
        return None
    return _reinstall(uv, tools, latest, check)


def _reinstall(uv: str, tools: dict[str, str], latest: str, check: bool) -> str | None:
    installed = tools[PACKAGE]
    if busy := _busy(uv, installed):
        return busy
    if check:
        print(f"servidor: v{installed} → v{latest} (--check, sin cambios)")
        return "--check"
    if OLD_TOOL in tools:
        removed = _command(uv, "tool", "uninstall", OLD_TOOL)
        print(f"uv tool uninstall {OLD_TOOL}: {_summary(removed)}")
    done = _command(uv, "tool", "install", f"{PACKAGE}=={latest}")
    print(f"servidor: v{installed} → v{latest}: {_summary(done)}")
    return None if done and done.returncode == 0 else "falló uv tool install"


def stale_registrations(root: Path, latest: str) -> list[tuple[Path, str]]:
    """``.mcp.json`` files under ``root`` pinning ``episteme-memory`` to another version."""
    found = []
    for project in _sync().projects(root):
        path = project / ".mcp.json"
        for pinned in _pins(path):
            if pinned != latest:
                found.append((path, pinned))
    return found


def _pins(path: Path) -> list[str]:
    try:
        servers = json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {})
    except (OSError, ValueError, AttributeError):
        return []
    entries = servers.values() if isinstance(servers, dict) else []
    return [pin for server in entries for pin in _server_pins(server)]


def _server_pins(server: object) -> list[str]:
    args = server.get("args") if isinstance(server, dict) else None
    if not isinstance(args, list):
        return []
    matches = (PINNED.fullmatch(arg) for arg in args if isinstance(arg, str))
    return [match[1] for match in matches if match]


def update_claude_plugins() -> bool:
    """Update the marketplace and both plugins with ``claude``; False without it."""
    claude = shutil.which("claude")
    if not claude:
        return False
    for args in (
        ("plugin", "marketplace", "update", "episteme"),
        ("plugin", "update", "episteme@episteme"),
        ("plugin", "update", "episteme-docs@episteme"),
    ):
        print(f"claude {' '.join(args)}: {_summary(_command(claude, *args))}")
    return True


def sync_projects(roots: list[Path], check: bool) -> None:
    args = [sys.executable, "-I", str(PLUGIN / "hooks" / "episteme-sync.py"), "--global"]
    for root in roots:
        args += ["--root", str(root)]
    if check:
        args.append("--check")
    done = _command(*args)
    if done is None:
        print("episteme-sync: no se pudo ejecutar")
        return
    print((done.stdout + done.stderr).rstrip())


def coherence(server: str | None, latest: str, why: str | None, plugins_ran: bool) -> None:
    plugin = _sync().version()
    print(f"episteme: servidor {server or '?'}, plugin v{plugin}, última {latest}")
    if why:
        print(f"  el servidor no está en la última: {why}")
    if plugin != latest.removeprefix("v"):
        if plugins_ran:
            print("  el plugin cambia al reiniciar Claude Code o con /reload-plugins")
        else:
            print("  pon al día el plugin: claude plugin update episteme@episteme")


def run(roots: list[Path], check: bool) -> None:
    tagged = sibling("episteme-messages.py", "episteme_messages").remote_version()
    if not tagged:
        print("episteme: no se pudo leer la última versión publicada; no se instala nada")
        return
    latest = tagged.removeprefix("v")
    why = update_server(latest, check)
    for root in roots:
        for path, pinned in stale_registrations(root.resolve(), latest):
            print(f"registro uvx {PACKAGE}=={pinned} (última {latest}), cámbialo a mano: {path}")
    plugins_ran = not check and update_claude_plugins()
    sync_projects([root.resolve() for root in roots], check)
    uv = shutil.which("uv")
    server = uv_tools(uv).get(PACKAGE) if uv else None
    coherence(f"v{server}" if server else None, tagged, why, plugins_ran)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, action="append", default=[])
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure:  # a cp1252 console must not fail on "→"
        reconfigure(errors="replace")
    try:  # a person's command: any failure is one line and exit code 0, never a traceback
        run(opts.root, opts.check)
    except Exception as error:
        print(f"episteme-update: falló ({type(error).__name__}: {error})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
