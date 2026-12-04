"""SessionStart hook: the state of the work in git and GitHub, as context for Claude.

Runs on every source (startup, resume, clear, compact) and adds to the context the current
branch and its sync with the remote, local branches not merged into BASE_BRANCH, other
worktrees, the last tag, the «Sin publicar» entries of .github/CHANGELOG.md (or, if missing,
the root CHANGELOG.md) and, when ``gh`` is installed, the open pull requests and issues.

Reads ``cwd`` from the hook's JSON on stdin and prints
{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ...}}, with no
systemMessage. Outside a git repo, with bad input or on any failure it prints {} and exits 0:
every part is best-effort, and a line whose command fails (or is missing) is left out.
Standard library only.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

BASE_BRANCH = "main"
HEADER = "episteme · estado del trabajo"
GH_TIMEOUT = 6
GIT_TIMEOUT = 3
GIT_SAFE = ("git", "-c", "core.fsmonitor=false")  # never a repo's fsmonitor command
BUDGET = 10  # seconds for all of git and gh, well under the hook's timeout of 15
DEADLINE = time.monotonic() + BUDGET  # taken when the hook starts
DESC_MAX = 110
CHANGELOG_MAX = 6
GH_QUERIES = {
    "PR abiertos": [
        "gh", "pr", "list", "--state", "open", "--json", "number,title,headRefName",
        "--jq", '.[] | "#\\(.number) \\(.title) [\\(.headRefName)]"',
    ],
    "Issues abiertos": [
        "gh", "issue", "list", "--state", "open", "--json", "number,title",
        "--jq", '.[] | "#\\(.number) \\(.title)"',
    ],
}


def run(args: list[str], root: Path) -> str | None:
    """Return git's stdout for ``args``, or None if it fails, times out or the budget is spent.

    Without the repo's fsmonitor command or the system config: the repo may be a clone.
    """
    timeout = min(GIT_TIMEOUT, DEADLINE - time.monotonic())
    if timeout <= 0:
        return None
    try:
        # fixed argv, no shell.
        done = subprocess.run(  # nosec B603
            [*GIT_SAFE, *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def start_gh(root: Path) -> dict[str, subprocess.Popen[str]]:
    """Launch the gh queries at once (they are the slow part); none without gh."""
    if shutil.which("gh") is None:
        return {}
    procs = {}
    for label, args in GH_QUERIES.items():
        try:
            # fixed argv, no shell.
            procs[label] = subprocess.Popen(  # nosec B603
                args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8",
            )
        except OSError:
            continue
    return procs


def gh_line(label: str, proc: subprocess.Popen[str], deadline: float) -> str:
    try:
        out, _ = proc.communicate(timeout=max(deadline - time.monotonic(), 0.1))
    except subprocess.TimeoutExpired:
        proc.kill()
        return f"- {label}: sin respuesta de gh en {GH_TIMEOUT} s"
    if proc.returncode != 0:
        return f"- {label}: gh falló"
    items = [line for line in out.strip().splitlines() if line]
    return f"- {label}: " + ("; ".join(items) if items else "ninguno")


def finish_gh(procs: dict[str, subprocess.Popen[str]], deadline: float) -> list[str]:
    return [gh_line(label, proc, deadline) for label, proc in procs.items()]


def ahead_behind(line: str) -> str:
    ahead, behind = line.split(" ")[2:4]
    if ahead != "+0" or behind != "-0":
        return f" ({ahead} {behind} respecto de su remoto)"
    return " (al día con su remoto)"


def branch_line(root: Path) -> str | None:
    out = run(["status", "--porcelain=v2", "--branch"], root)
    if out is None:
        return None
    branch, sync, changes = "?", "", 0
    for line in out.splitlines():
        if line.startswith("# branch.head "):
            branch = line.split(" ", 2)[2]
        elif line.startswith("# branch.ab "):
            sync = ahead_behind(line)
        elif not line.startswith("#"):
            changes += 1
    return f"- Rama: {branch}{sync}; archivos con cambios sin commit: {changes}"


def branches_line(root: Path) -> str | None:
    out = run(["branch", "--no-merged", BASE_BRANCH, "--format=%(refname:short)"], root)
    if out is None:
        return None
    names = out.split()
    return f"- Ramas locales sin mezclar en {BASE_BRANCH}: " + (", ".join(names) or "ninguna")


def worktrees_line(root: Path) -> str | None:
    out = run(["worktree", "list", "--porcelain"], root)
    if out is None:
        return None
    prefix = "worktree "
    paths = [line.removeprefix(prefix) for line in out.splitlines() if line.startswith(prefix)]
    extra = [p for p in paths if Path(p).resolve() != root.resolve()]
    return "- Worktrees aparte: " + (", ".join(extra) if extra else "ninguno")


def tag_line(root: Path) -> str | None:
    out = run(["describe", "--tags", "--abbrev=0"], root)
    return f"- Último tag: {out}" if out else None


def unreleased(text: str) -> list[str]:
    inside, entries = False, []
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = "Sin publicar" in line or "Unreleased" in line
        elif inside and line.startswith("- "):
            entries.append(line[2:].strip())
    return entries


def changelog_lines(root: Path) -> list[str]:
    for path in (root / ".github" / "CHANGELOG.md", root / "CHANGELOG.md"):
        try:
            entries = unreleased(path.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            continue
    else:
        return []
    if not entries:
        return ["- CHANGELOG «Sin publicar»: vacío"]
    shown = [f"  - {shorten(e)}" for e in entries[:CHANGELOG_MAX]]
    more = len(entries) - CHANGELOG_MAX
    if more > 0:
        shown.append(f"  - … y {more} más")
    return [f"- CHANGELOG «Sin publicar»: {len(entries)} entradas", *shown]


def shorten(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= DESC_MAX else text[: DESC_MAX - 1] + "…"


def repo_root(cwd: str) -> Path | None:
    """The top folder of the git repo that holds ``cwd``, or None outside git."""
    if not cwd or not Path(cwd).is_dir():
        return None
    top = run(["rev-parse", "--show-toplevel"], Path(cwd))
    return Path(top) if top else None


def build(root: Path) -> str:
    """The work state of the repo at ``root``, as context for Claude."""
    procs = start_gh(root)
    gh_deadline = min(time.monotonic() + GH_TIMEOUT, DEADLINE)  # one budget for all queries
    state = [branch_line(root), branches_line(root), worktrees_line(root), tag_line(root)]
    lines = [
        HEADER,
        "",
        *[line for line in state if line],
        *changelog_lines(root),
        *finish_gh(procs, gh_deadline),
    ]
    return "\n".join(lines) + "\n"


def output(payload: object) -> dict:
    """The hook's answer for ``payload``: the context, or {} when there is nothing to say."""
    if not isinstance(payload, dict):
        return {}
    cwd = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or ""
    root = repo_root(str(cwd))
    if root is None:
        return {}
    return {
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": build(root)}
    }


def main() -> None:
    try:
        answer = output(json.load(sys.stdin))
    # A failing hook must never get in the way of the session.
    except Exception:  # nosec B110
        answer = {}
    print(json.dumps(answer, ensure_ascii=False))


if __name__ == "__main__":
    main()
