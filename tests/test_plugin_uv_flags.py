"""Every ``uv run`` a plugin hook launches ignores the ``uv.toml`` of the current folder."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

PLUGIN = Path(__file__).parents[1] / "plugin"
HOOK_FILES = [
    PLUGIN / "hooks" / "hooks.json",
    PLUGIN / "skills" / "agy" / "hooks.json",
    PLUGIN / "skills" / "copilot" / "episteme.json",
]


def _commands(node: object) -> list[str]:
    """Every ``command`` and ``bash`` string of a hooks file, wherever it is nested."""
    children = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    own = [v for k, v in node.items() if k in ("command", "bash")] if isinstance(node, dict) else []
    return [c for c in own if isinstance(c, str)] + [c for v in children for c in _commands(v)]


@pytest.mark.parametrize("path", HOOK_FILES, ids=lambda p: p.parent.name)
def test_every_uv_run_of_a_hook_file_has_no_config(path: Path) -> None:
    commands = [c for c in _commands(json.loads(path.read_text(encoding="utf-8"))) if "uv run" in c]

    assert commands
    assert all(c.startswith("uv run --no-config ") for c in commands), commands


def test_digest_prefix_agrees_with_the_hook_condition_and_the_extractor_agent() -> None:
    prefix = runpy.run_path(str(PLUGIN / "hooks" / "digest-allow.py"))["PREFIX"]
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    [entry] = hooks["hooks"]["PreToolUse"]
    [hook] = entry["hooks"]
    agent = (PLUGIN / "agents" / "extractor.md").read_text(encoding="utf-8")

    assert hook["if"] == f"Bash({prefix}*)"
    assert hook["command"].startswith(prefix.rstrip() + ' "')
    assert any(line.strip().startswith(prefix) for line in agent.splitlines())


@pytest.mark.parametrize("script", ["episteme-hook.py", "episteme-sync.py", "episteme-update.py"])
def test_the_shebang_of_a_hook_script_has_no_config(script: str) -> None:
    first = (PLUGIN / "hooks" / script).read_text(encoding="utf-8").splitlines()[0]

    assert first == "#!/usr/bin/env -S uv run --no-config --quiet --script"
