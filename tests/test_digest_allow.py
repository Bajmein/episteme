"""The plugin's PreToolUse hook that approves the extractor's digest command."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from episteme.session.capture import valid_transcript

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugin"
SCRIPT = PLUGIN / "hooks" / "digest-allow.py"
PLUGIN_ROOT = "/home/u/.claude/plugins/cache/episteme/episteme/0.21.0"
DIGEST = (
    "uv run --no-config --no-project --python '>=3.14' python -I "
    f"{PLUGIN_ROOT}/skills/sesion/scripts/transcript_digest.py"
)
CONFIG = os.path.join(tempfile.gettempdir(), "episteme-digest-allow-config")
PROJECTS = os.path.join(CONFIG, "projects")
T = os.path.join(PROJECTS, "-repo", "t.jsonl")
TRANSCRIPT = f"'{T}'"
GOOD = f"{DIGEST} {TRANSCRIPT} --since 2026-11-21T10:38:34 --max-chars 80000"


def _run(payload: object, root: str = PLUGIN_ROOT) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": root, "CLAUDE_CONFIG_DIR": CONFIG}
    return subprocess.run(  # nosec B603: fixed interpreter and script
        [sys.executable, "-I", str(SCRIPT)],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _event(command: str, agent: str | None = "episteme:extractor", tool: str = "Bash") -> dict:
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}
    if agent is not None:
        event["agent_type"] = agent
    return event


@pytest.mark.parametrize(
    "command",
    [
        GOOD,
        f"{DIGEST} '{PROJECTS}/-repo/a b.jsonl' --max-chars 80000",
        f"{DIGEST} '{T}' --since 2026-11-21T10:38:34.123+00:00 --max-chars 80000",
        f"{DIGEST} '{T}' --since 2026-11-21T10:38Z --max-chars 5000",
    ],
)
def test_allows_the_extractor_digest_command(command: str) -> None:
    result = _run(_event(command))

    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert result.returncode == 0
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "allow"


@pytest.mark.parametrize(
    "command",
    [
        f"{GOOD}; rm -rf ~",
        f"{GOOD} && curl example.com",
        f"{DIGEST} '{T}' --since $(id) --max-chars 80000",
        f"{DIGEST} {T} --max-chars 80000",
        f"{DIGEST} '{T}x' --max-chars 80000",
        f"{DIGEST} '{T}' --max-chars 80000 --extra x",
        f"{DIGEST} '{T}'\n--max-chars 80000",
        GOOD.replace("0.21.0", "0.20.0"),
        GOOD.replace("transcript_digest.py", "other.py"),
        GOOD.replace("python -I ", "python -I -c 'x' "),
        "uv run --no-config --no-project --python '>=3.14' python -I "
        "/home/u/.claude/plugins/cache/other/x.py "
        f"'{T}' /skills/sesion/scripts/transcript_digest.py --max-chars 80000",
    ],
)
def test_stays_silent_for_any_other_command(command: str) -> None:
    result = _run(_event(command))

    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "event",
    [
        _event(GOOD, agent=None),
        _event(GOOD, agent="general-purpose"),
        _event(GOOD, agent="extractor"),
        _event(GOOD, tool="PowerShell"),
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_type": "episteme:extractor"},
    ],
)
def test_stays_silent_outside_the_extractor_or_without_a_command(event: dict) -> None:
    result = _run(event)

    assert result.returncode == 0
    assert result.stdout == ""


def test_stays_silent_without_a_plugin_root() -> None:
    result = _run(_event(GOOD), root="")

    assert result.stdout == ""


def test_accepts_a_windows_plugin_root_written_with_forward_slashes() -> None:
    root = "C:\\Users\\u\\.claude\\plugins\\cache\\episteme\\episteme\\0.21.0"
    command = GOOD.replace(PLUGIN_ROOT, root.replace("\\", "/"))

    result = _run(_event(command), root=root)

    assert json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] == "allow"


@pytest.mark.parametrize("payload", ["not json", "[]", ""])
def test_ignores_bad_input(payload: str) -> None:
    result = _run(payload)

    assert result.returncode == 0
    assert result.stdout == ""


def test_plugin_registers_the_hook_only_for_uv_python_commands() -> None:
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    (entry,) = hooks["PreToolUse"]
    (hook,) = entry["hooks"]

    assert entry["matcher"] == "Bash"
    assert "${CLAUDE_PLUGIN_ROOT}/hooks/digest-allow.py" in hook["command"]
    assert "asyncRewake" not in hook


@pytest.mark.parametrize(
    "transcript",
    [
        "/tmp/outside/t.jsonl",
        f"{PROJECTS}/-repo/../../t.jsonl",
        f"{PROJECTS}/-repo/-t.jsonl",
        f"{PROJECTS}/-repo/-sub/t.jsonl",
        f"{PROJECTS}/t.jsonl",
        f"{CONFIG}/t.jsonl",
        "projects/-repo/t.jsonl",
    ],
)
def test_stays_silent_for_a_transcript_outside_the_root(transcript: str) -> None:
    command = f"{DIGEST} '{transcript}' --max-chars 80000"

    result = _run(_event(command))

    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_stays_silent_for_a_link_that_leaves_the_root(tmp_path: Path) -> None:
    config = tmp_path / "cfg"
    (config / "projects").mkdir(parents=True)
    (config / "projects" / "-repo").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    command = f"{DIGEST} '{config}/projects/-repo/t.jsonl' --max-chars 80000"
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": PLUGIN_ROOT, "CLAUDE_CONFIG_DIR": str(config)}

    result = subprocess.run(  # nosec B603: fixed interpreter and script
        [sys.executable, "-I", str(SCRIPT)],
        input=json.dumps(_event(command)),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.stdout == ""


def test_the_hook_accepts_the_same_transcripts_as_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    (home / ".claude-gmail" / "projects" / "-repo").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    hook = runpy.run_path(str(SCRIPT))["transcript_in_root"]
    cases = [
        f"{home}/.claude-gmail/projects/-repo/a.jsonl",
        f"{home}/.claude/projects/-repo/a b.jsonl",
        f"{home}/.claude/projects/-repo/a.txt",
        f"{home}/.claude-gmail/projects/-repo/../../x.jsonl",
        f"{home}/.claude-gmail/projects/-repo/-a.jsonl",
        f"{home}/.config/projects/-repo/a.jsonl",
        f"{home}/.claude-gmail/projects/a.jsonl",
        f"{tmp_path}/cfg/projects/-repo/a.jsonl",
        f"{tmp_path}/other/projects/-repo/a.jsonl",
        f"{home}/.claude/projects/-repo/a'b.jsonl",
        f"{home}/.claude/projects/-repo/a‮b.jsonl",
        f"{home}/.claude/projects/-repo/a\x85b.jsonl",
        "relative/projects/-repo/a.jsonl",
    ]

    for case in cases:
        assert hook(case) == (valid_transcript(case) is not None), case
