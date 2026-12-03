#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Bring a project's episteme config up to date with the plugin this script ships in.

Each part is synced only when the project already has it:

- agy (``.agents/hooks/episteme-hook.py`` or ``episteme`` in ``.agents/hooks.json``): the hook
  copies (``episteme-hook.py`` and ``episteme-messages.py``), the ``episteme`` key of
  ``.agents/hooks.json`` (``skills/agy/hooks.json``) and ``eager`` on five tools of
  ``.agents/mcp_config.json``, whose command and args stay.
- Copilot CLI (``.github/hooks/episteme-hook.py`` or ``.github/hooks/episteme.json``): the
  hook copies, ``.github/hooks/episteme.json`` (``skills/copilot/episteme.json``) and the rule
  ``.github/instructions/episteme.instructions.md`` (``rules/AGENTS.md``). Copilot ignores
  ``.github/mcp.json`` when the root has a ``.mcp.json``: an untracked ``.mcp.json`` gains
  ``episteme`` (and ``disabledMcpjsonServers`` in ``.claude/settings.local.json``, so Claude
  Code keeps its own registration); a tracked one only gets a warning.
- Claude Code (``.claude/settings*.json`` with an ``mcp_tool`` hook of ``episteme``), against
  ``skills/setup/settings.json``: a hook is ``(event, tool, mode or action)``; a missing one is
  added with the template's matcher, one with another ``input`` gets the template's input in
  place, an extra one is only reported. Missing ``allow`` and ``deny`` rules are added. A
  ``.bak-episteme-v<version>`` copy is kept before the first change.

``--global`` also reinstalls agy's plugin when its version differs and updates Copilot's.
It never touches the server's version. ``--check`` writes nothing. Standard library only,
no network; one line per change and exit code 0, so one broken project stops nothing.

Usage: ``episteme-sync.py (--project <dir> | --root <dir> ...) [--global] [--check]``.
``episteme-hook.py --client claude`` calls ``sync_project`` at session start.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess  # nosec B404
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PLUGIN = Path(__file__).resolve().parents[1]
HOOK = PLUGIN / "hooks" / "episteme-hook.py"
MESSAGES = PLUGIN / "hooks" / "episteme-messages.py"  # loaded by the hook: copied with it
SETTINGS_TEMPLATE = PLUGIN / "skills" / "setup" / "settings.json"
AGY_TEMPLATE = PLUGIN / "skills" / "agy" / "hooks.json"
COPILOT_TEMPLATE = PLUGIN / "skills" / "copilot" / "episteme.json"
RULE = PLUGIN / "rules" / "AGENTS.md"
RULE_HEADER = '---\napplyTo: "**"\n---\n\n'
EAGER = ("context", "search", "read", "remember", "revise", "messages")
SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
MAX_DEPTH = 7  # folders below each --root
SKIP_DIRS = {"node_modules", ".git", ".venv"}
TIMEOUT = 120  # seconds per agy, copilot or git call
COPILOT_PLUGIN = re.compile(r"\s*(?:[•*-]\s*)?episteme(?:@\S+)?(?:\s|$)")


@dataclass
class Report:
    """What a run changed (or would change, with ``check``)."""

    check: bool = False
    lines: list[str] = field(default_factory=list)
    changed: int = 0
    warnings: int = 0

    def change(self, path: Path, detail: str) -> None:
        self.changed += 1
        self.lines.append(f"{detail} {path}")

    def warn(self, text: str) -> None:
        self.warnings += 1
        self.lines.append(f"aviso: {text}")


def version() -> str:
    """The version of this plugin (``.claude-plugin/plugin.json``)."""
    return _json(PLUGIN / ".claude-plugin" / "plugin.json")["version"]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _json_or_empty(path: Path) -> dict[str, Any]:
    """The JSON object in ``path``, or {} when the file is missing or blank."""
    if not path.is_file() or not path.read_text(encoding="utf-8").strip():
        return {}
    return _json(path)


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _put(report: Report, path: Path, text: str, backup: bool = False) -> None:
    """Write ``text`` to ``path`` when it differs, keeping a backup first if asked."""
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    if old == text:
        return
    report.change(path, "añadido" if old is None else "actualizado")
    if report.check:
        return
    if backup and old is not None:
        saved = path.with_name(f"{path.name}.bak-episteme-v{version()}")
        if not saved.exists():
            saved.write_text(old, encoding="utf-8", newline="")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _put_json(report: Report, path: Path, data: Any, backup: bool = False) -> None:
    """Write ``data`` when it differs from what ``path`` holds (formatting aside)."""
    if path.is_file() and _json(path) == data:
        return
    _put(report, path, _dump(data), backup)


def _copy_hook(report: Report, folder: Path) -> None:
    """Copy ``episteme-hook.py`` and its ``episteme-messages.py`` into ``folder``."""
    for source in (MESSAGES, HOOK):  # the module first: a new hook never runs without it
        _put(report, folder / source.name, source.read_text(encoding="utf-8"))


# agy


def has_agy(root: Path) -> bool:
    hooks = root / ".agents" / "hooks.json"
    return (root / ".agents" / "hooks" / "episteme-hook.py").is_file() or (
        "episteme" in _json_or_empty(hooks)
    )


def sync_agy(report: Report, root: Path) -> None:
    """The hook copy, the ``episteme`` hooks and the eager tools of agy's project config."""
    agents = root / ".agents"
    _copy_hook(report, agents / "hooks")
    hooks = agents / "hooks.json"
    _put_json(report, hooks, {**_json_or_empty(hooks), **_json(AGY_TEMPLATE)})
    _eager_tools(report, agents / "mcp_config.json")
    global_config = Path.home() / ".gemini" / "config" / "mcp_config.json"
    try:  # only a notice: a broken global file must not stop the project
        servers = _json_or_empty(global_config).get("mcpServers", {})
        found = "episteme" in servers
    except (ValueError, AttributeError, TypeError) as exc:
        report.warn(f"{global_config}: {type(exc).__name__}: {exc}")
        return
    if found:
        report.warn(f"{global_config} define episteme y tapa el de {root} (quítalo)")


def _eager_tools(report: Report, path: Path) -> None:
    config = _json_or_empty(path)
    server = config.get("mcpServers", {}).get("episteme")
    if not server:
        return
    tools = {**server.get("tools", {})}
    for name in EAGER:
        tools[name] = {**tools.get(name, {}), "eager": True}
    servers = {**config["mcpServers"], "episteme": {**server, "tools": tools}}
    _put_json(report, path, {**config, "mcpServers": servers})


# Copilot CLI


def has_copilot(root: Path) -> bool:
    hooks = root / ".github" / "hooks"
    return (hooks / "episteme-hook.py").is_file() or (hooks / "episteme.json").is_file()


def sync_copilot(report: Report, root: Path) -> None:
    """The hook copy, its ``episteme.json``, the rule and the ``.mcp.json`` that Copilot reads."""
    github = root / ".github"
    _copy_hook(report, github / "hooks")
    _put(report, github / "hooks" / "episteme.json", COPILOT_TEMPLATE.read_text(encoding="utf-8"))
    rule = RULE_HEADER + RULE.read_text(encoding="utf-8")
    _put(report, github / "instructions" / "episteme.instructions.md", rule)
    _root_mcp_json(report, root)


def _root_mcp_json(report: Report, root: Path) -> None:
    """Copilot ignores ``.github/mcp.json`` next to a root ``.mcp.json``: put episteme there."""
    mcp = root / ".mcp.json"
    if not mcp.is_file():
        return
    config = _json(mcp)
    if "episteme" in config.get("mcpServers", {}):
        return
    if _tracked(root, ".mcp.json"):
        report.warn(
            f"{mcp} está versionado y no trae episteme: Copilot no verá episteme "
            "(añádelo a mano o saca .mcp.json de git)"
        )
        return
    server = _json_or_empty(root / ".github" / "mcp.json").get("mcpServers", {}).get("episteme")
    if not server:
        report.warn(f"{mcp} tapa .github/mcp.json, que no trae episteme: corre /episteme:copilot")
        return
    entry = {"type": "stdio", "command": server["command"], "args": server.get("args", [])}
    servers = {**config.get("mcpServers", {}), "episteme": entry}
    _put_json(report, mcp, {**config, "mcpServers": servers})
    _disable_in_claude(report, root / ".claude" / "settings.local.json")


def _tracked(root: Path, name: str) -> bool:
    """Whether git tracks ``name`` (False outside a repo); True when git cannot run."""
    try:  # git from PATH, without a shell and with a fixed list of arguments
        run = subprocess.run(  # nosec B603 B607
            ["git", "ls-files", "--error-unmatch", name],
            cwd=root,
            capture_output=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return run.returncode == 0


def _disable_in_claude(report: Report, path: Path) -> None:
    """``disabledMcpjsonServers``: Claude Code keeps its local registration of episteme."""
    settings = _json_or_empty(path)
    disabled = settings.get("disabledMcpjsonServers", [])
    if "episteme" in disabled:
        return
    new = {**settings, "disabledMcpjsonServers": [*disabled, "episteme"]}
    _put_json(report, path, new, backup=True)


# Claude Code

type HookKey = tuple[str, str, str]


def _key(event: str, hook: dict[str, Any]) -> HookKey | None:
    """``(event, tool, mode or action)`` of an episteme ``mcp_tool`` hook, else None."""
    if hook.get("type") != "mcp_tool" or hook.get("server") != "episteme":
        return None
    given = hook.get("input") or {}
    return event, hook.get("tool", ""), given.get("mode") or given.get("action") or ""


def _hooks(settings: dict[str, Any]) -> Iterator[tuple[HookKey, dict[str, Any]]]:
    """Each episteme ``mcp_tool`` hook of the settings, with its key."""
    for event, groups in (settings.get("hooks") or {}).items():
        hooks = (hook for group in groups for hook in group.get("hooks", []))
        for hook in hooks:
            key = _key(event, hook)
            if key:
                yield key, hook


def has_claude(path: Path) -> bool:
    return path.is_file() and any(True for _ in _hooks(_json(path)))


def sync_claude(report: Report, path: Path) -> None:
    """Add what the template has and the settings lack; extra hooks are only reported."""
    template = _json(SETTINGS_TEMPLATE)
    settings = json.loads(path.read_text(encoding="utf-8"))  # a copy we can change
    wanted = dict(_hooks(template))
    have = {key for key, _ in _hooks(settings)}
    _update_inputs(settings, wanted)
    _add_missing(settings, template, have)
    _add_permissions(settings, template)
    for event, tool, mode in sorted(have - wanted.keys()):
        report.warn(f"{path}: hook {event}/{tool} {mode} no está en la plantilla de episteme")
    _put_json(report, path, settings, backup=True)


def _update_inputs(settings: dict[str, Any], wanted: dict[HookKey, dict[str, Any]]) -> None:
    for key, hook in _hooks(settings):
        if key in wanted:
            hook["input"] = wanted[key]["input"]


def _add_missing(settings: dict[str, Any], template: dict[str, Any], have: set[HookKey]) -> None:
    """Each template group with a missing hook is added with only the missing hooks."""
    events = settings.setdefault("hooks", {})
    for event, groups in template["hooks"].items():
        for group in groups:
            missing = [h for h in group["hooks"] if _key(event, h) not in have]
            if missing:
                events.setdefault(event, []).append({**group, "hooks": missing})


def _add_permissions(settings: dict[str, Any], template: dict[str, Any]) -> None:
    perms = settings.setdefault("permissions", {})
    for kind, rules in template["permissions"].items():
        current = perms.get(kind, [])
        perms[kind] = [*current, *(r for r in rules if r not in current)]


# A project, a tree and the global plugins


def sync_project(root: Path, check: bool = False) -> Report:
    """Bring one project's episteme config up to date (files only, never global)."""
    report = Report(check=check)
    _part(report, root, "agy", lambda: has_agy(root) and sync_agy(report, root))
    _part(report, root, "copilot", lambda: has_copilot(root) and sync_copilot(report, root))
    for name in SETTINGS:
        path = root / name
        _part(report, root, name, lambda path=path: has_claude(path) and sync_claude(report, path))
    return report


def _part(report: Report, root: Path, label: str, run: Callable[[], object]) -> None:
    """Run one part of ``sync_project``; a failure is a warning and the other parts go on."""
    try:
        run()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        report.warn(f"{root} ({label}): {type(exc).__name__}: {exc}")


def walk(root: Path, depth: int = 0) -> Iterator[Path]:
    """The files under ``root``, without symlinks, ``node_modules``, ``.git`` or ``.venv``."""
    if depth > MAX_DEPTH:
        return
    for path in _entries(root):
        if path.is_dir():
            yield from walk(path, depth + 1)
        else:
            yield path


def _entries(folder: Path) -> list[Path]:
    """What ``folder`` holds, without symlinks or skipped folders; [] when it cannot be read."""
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return []
    return [p for p in entries if not p.is_symlink() and p.name not in SKIP_DIRS]


def projects(root: Path) -> list[Path]:
    """The folders under ``root`` with a ``.claude``, ``.agents`` or ``.github/hooks`` file."""
    found = set()
    for path in walk(root):
        if path.parent.name in {".claude", ".agents"}:
            found.add(path.parents[1])
        elif path.parent.name == "hooks" and path.parents[1].name in {".agents", ".github"}:
            found.add(path.parents[2])
    return sorted(found)


def _command(*args: str) -> subprocess.CompletedProcess[str] | None:
    """Run agy or copilot from PATH (never a shell), from the home folder; None if it fails."""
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


def docs_plugin() -> Path | None:
    """``episteme-docs`` next to this plugin: ``plugin-docs/`` in a checkout, or the cache."""
    for path in (PLUGIN.parent / "plugin-docs", PLUGIN.parents[1] / "episteme-docs" / PLUGIN.name):
        if (path / ".claude-plugin" / "plugin.json").is_file():
            return path
    return None


def sync_agy_plugin(report: Report) -> None:
    """Reinstall agy's ``episteme`` (and ``episteme-docs``) when its version differs."""
    agy = shutil.which("agy")
    if not agy:
        return
    sources = {"episteme": PLUGIN, "episteme-docs": docs_plugin()}
    want = version()
    for plugin in _agy_plugins(agy):
        source = sources.get(plugin.get("name"))
        if not source or plugin.get("version") == want:
            continue
        report.change(source, f"agy {plugin['name']} {plugin.get('version')} → {want}:")
        if not report.check:
            _command(agy, "plugin", "install", str(source))


def _agy_plugins(agy: str) -> list[dict[str, Any]]:
    """``agy plugin list --json``, or [] when it fails or does not answer JSON."""
    listed = _command(agy, "plugin", "list", "--json")
    if not listed or listed.returncode != 0:
        return []
    try:
        plugins = json.loads(listed.stdout)
    except ValueError:
        return []
    return [p for p in plugins if isinstance(p, dict)] if isinstance(plugins, list) else []


def sync_copilot_plugin(report: Report) -> None:
    """``copilot plugin update episteme@episteme`` when Copilot has the plugin."""
    copilot = shutil.which("copilot")
    listed = _command(copilot, "plugin", "list") if copilot else None
    if not copilot or not listed:
        return
    if not any(COPILOT_PLUGIN.match(line) for line in listed.stdout.splitlines()):
        return
    report.lines.append("copilot plugin update episteme@episteme")
    if not report.check:
        _command(copilot, "plugin", "update", "episteme@episteme")


def sync_tree(report: Report, root: Path) -> None:
    """Sync each project under ``root``; a broken one is reported and the rest go on."""
    for project in projects(root):
        sync_safely(report, project)


def sync_safely(report: Report, root: Path) -> None:
    try:
        part = sync_project(root, report.check)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        report.warn(f"{root}: {type(exc).__name__}: {exc}")
        return
    report.lines += part.lines
    report.changed += part.changed
    report.warnings += part.warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", type=Path, action="append", default=[])
    parser.add_argument("--root", type=Path, action="append", default=[])
    parser.add_argument("--global", dest="with_global", action="store_true")
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure:  # a cp1252 console must not fail on "→"
        reconfigure(errors="replace")
    report = Report(check=opts.check)
    for root in opts.project:
        sync_safely(report, root.resolve())
    for root in opts.root:
        sync_tree(report, root.resolve())
    if opts.with_global:
        sync_agy_plugin(report)
        sync_copilot_plugin(report)
    for line in report.lines:
        print(line)
    verb = "cambiarían" if opts.check else "cambiados"
    print(f"episteme-sync v{version()}: {report.changed} archivos {verb}, {report.warnings} avisos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
