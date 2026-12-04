"""PreToolUse (Bash) hook: let the extractor run its transcript script without a prompt.

The ``episteme:extractor`` agent runs in the background and cannot ask for permission, so
its one shell command, ``transcript_digest.py`` of the ``sesion`` skill, has to be
approved beforehand. A permission rule cannot follow the plugin: its path changes with each
version, and a ``*`` in a Bash rule also matches spaces, which would let text the extractor
read from the transcript run another script. This hook approves only that exact command:
inside the extractor, the script of this very plugin version (``CLAUDE_PLUGIN_ROOT``), a
single-quoted ``.jsonl`` transcript that lies under ``~/.claude*/projects/`` or
``$CLAUDE_CONFIG_DIR/projects/`` (once resolved, with no ``..`` and no component below the
project folder that starts with ``-``), an optional ISO ``--since`` and ``--max-chars``.
The hooks do not import ``episteme``: ``transcript_in_root`` repeats the rule of
``valid_transcript`` in ``episteme.session.capture``, and a test keeps them equal.

Anything else gets no output, so Claude Code decides as usual. A hook ``allow`` never
skips a deny or ask rule. It never denies or blocks.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from typing import Any

AGENT = "episteme:extractor"
PREFIX = "uv run --no-config --no-project --python '>=3.14' python -I "
SCRIPT = "skills/sesion/scripts/transcript_digest.py"
ARGS = re.compile(
    r"'(?P<transcript>[^'\n]+\.jsonl)'"
    r"(?: --since \d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r" --max-chars \d{1,7}"
)
UNSAFE = re.compile(r"[\x00-\x1f'\"`$;|&<>]")
PATH_MAX = 4096
INVISIBLE = ("Cc", "Cf", "Zl", "Zp")  # control, format (bidi) and line-separator characters
REASON = "episteme: script del extractor (transcript_digest.py) de esta versión del plugin"


def _roots() -> list[str]:
    """The ``projects`` folders a transcript may live in, resolved."""
    home = os.path.expanduser("~")
    configs = [os.path.join(home, ".claude")]
    try:
        configs += [e.path for e in os.scandir(home) if e.name.startswith(".claude")]
    except OSError:
        pass
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        configs.append(os.environ["CLAUDE_CONFIG_DIR"])
    return [os.path.normcase(os.path.realpath(os.path.join(c, "projects"))) for c in configs]


def _below(path: str, root: str) -> list[str] | None:
    """The components of ``path`` under ``root`` (at least a project folder and a file)."""
    try:
        if os.path.commonpath([path, root]) != root:
            return None
    except ValueError:  # another drive
        return None
    parts = [p for p in re.split(r"[\\/]", path[len(root) :]) if p]
    return parts if len(parts) >= 2 else None


def _clean_path(raw: str) -> bool:
    """An absolute ``.jsonl`` with no shell, control or bidi character and no ``..``."""
    if len(raw) > PATH_MAX:
        return False
    if not raw.endswith(".jsonl"):
        return False
    if any(unicodedata.category(c) in INVISIBLE for c in raw):
        return False
    return UNSAFE.search(raw) is None and os.path.isabs(raw) and ".." not in re.split(r"[\\/]", raw)


def transcript_in_root(raw: str) -> bool:
    """True for an absolute ``.jsonl`` under a Claude ``projects`` folder (see the docstring)."""
    if not _clean_path(raw):
        return False
    real = os.path.normcase(os.path.realpath(raw))
    for root in _roots():
        parts = _below(real, root)
        if parts is not None:
            return not any(p.startswith("-") for p in parts[1:])
    return False


def _script(root: str) -> str:
    """The script path as the agent writes it: the plugin root with ``/`` separators."""
    return root.replace("\\", "/").rstrip("/") + "/" + SCRIPT


def _extractor_bash(data: dict[str, Any]) -> bool:
    """True when the call is a Bash command of the extractor agent."""
    return data.get("tool_name") == "Bash" and data.get("agent_type") == AGENT


def _command(data: dict[str, Any]) -> str:
    """The Bash command of the call, or ``""`` when there is none."""
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    return command if isinstance(command, str) else ""


def allowed(data: dict[str, Any], root: str) -> bool:
    """True only for the extractor's own digest command of the plugin at ``root``."""
    if not root or not _extractor_bash(data):
        return False
    head = PREFIX + _script(root) + " "
    command = _command(data)
    if not command.startswith(head):
        return False
    match = ARGS.fullmatch(command[len(head) :])
    return match is not None and transcript_in_root(match["transcript"])


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (ValueError, OSError):
        return
    if isinstance(data, dict) and allowed(data, os.environ.get("CLAUDE_PLUGIN_ROOT", "")):
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                    "permissionDecisionReason": REASON}
        sys.stdout.write(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    main()
