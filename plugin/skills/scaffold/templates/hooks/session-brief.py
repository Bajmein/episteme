#!/usr/bin/env python3
"""SessionStart hook: a map of the repo and the index of its rules.

Module session-brief of /episteme:scaffold (local by default). startup, clear and compact get
the map of MAP_DIRS (first paragraph of each Python module docstring; left out when there is no
Python) and the index of .claude/rules/. resume and fork get nothing: it is already in the
resumed conversation. The state of git and GitHub comes from the episteme plugin's work-state
hook.

Prints {"systemMessage": ..., "hookSpecificOutput": {"hookEventName": "SessionStart",
"additionalContext": ...}}: the systemMessage is a bold cyan line for the person.
Every part is best-effort: if a file fails (or is missing), only its line is left out.
Standard library only.
"""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

# Filled in by /episteme:scaffold with the detected source folders (relative to the repo root).
MAP_DIRS = ["src", "scripts"]
ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
DESC_MAX = 110
FULL_SOURCES = {"startup", "clear", "compact"}
NOTICE_STYLE = "\x1b[1;36m"
NOTICE_RESET = "\x1b[0m"


def shorten(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= DESC_MAX else text[: DESC_MAX - 1] + "…"


def module_summary(path: Path) -> str:
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
    except (OSError, SyntaxError, ValueError):
        return "?"
    return shorten((doc or "").strip().split("\n\n")[0]) or "(sin docstring)"


def module_map(base: str) -> list[str]:
    folder = ROOT / base
    files = sorted(folder.rglob("*.py")) if folder.is_dir() else []
    if not files:
        return []
    lines = [f"## Mapa de {base}/ (primer párrafo del docstring de cada módulo)", ""]
    lines += [f"- `{p.relative_to(folder).as_posix()}`: {module_summary(p)}" for p in files]
    return [*lines, ""]


# @CodeScene(disable:"Complex Method")
def rule_paths(path: Path) -> list[str]:
    """The `paths:` globs of a rule's frontmatter (simple YAML list, no parser needed)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    if not lines or lines[0].strip() != "---":
        return []
    globs, in_paths = [], False
    for line in lines[1:]:
        stripped = line.strip()
        if stripped == "---":
            break
        if line.startswith("paths:"):
            in_paths = True
        elif in_paths and stripped.startswith("- "):
            globs.append(stripped[2:].strip().strip("\"'"))
        elif stripped:
            in_paths = False
    return globs


def rules_index() -> list[str]:
    rules = sorted((ROOT / ".claude" / "rules").glob("*.md"))
    if not rules:
        return []
    lines = [
        "## Reglas de .claude/rules/",
        "",
        "Una regla se carga cuando Read, Edit o Write toca un archivo que coincide con sus rutas.",
        "",
    ]
    for rule in rules:
        globs = rule_paths(rule)
        listed = ", ".join(f"`{g}`" for g in globs) if globs else "siempre"
        lines.append(f"- `{rule.name}`: {listed}")
    return [*lines, ""]


def count_items(section: list[str]) -> int:
    return sum(1 for line in section if line.startswith("- `"))


def full_parts() -> tuple[list[str], list[str]]:
    """The map and the rules index, with their part of the notice."""
    modules = [line for base in MAP_DIRS for line in module_map(base)]
    rules = rules_index()
    parts = [f"índice de {count_items(rules)} reglas"]
    if modules:
        parts.insert(0, f"mapa de {count_items(modules)} módulos")
    return modules + rules, parts


def build(source: str) -> tuple[str, str]:
    """The context for Claude and the one-line notice for the person."""
    extra, parts = full_parts()
    lines = [f"Contexto de inicio (hook session-brief, source={source})", "", *extra]
    notice = "▶ session-brief: contexto inicial cargado (" + ", ".join(parts) + ")"
    return "\n".join(lines).rstrip() + "\n", notice


def paint(text: str) -> str:
    """Bold cyan for the terminal; plain with NO_COLOR."""
    if os.environ.get("NO_COLOR"):
        return text
    return f"{NOTICE_STYLE}{text}{NOTICE_RESET}"


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        payload = {}
    source = (payload.get("source") if isinstance(payload, dict) else None) or "startup"
    if source not in FULL_SOURCES:
        print("{}")
        return
    text, notice = build(source)
    print(
        json.dumps({
            "systemMessage": paint(notice),
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text},
        })
    )


if __name__ == "__main__":
    main()
