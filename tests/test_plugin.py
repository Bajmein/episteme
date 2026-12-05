"""Consistency of the Claude Code plugin and marketplace shipped in the repo."""

from __future__ import annotations

import json
import re
import runpy
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugin"
SKILLS = PLUGIN / "skills"
DOCS_PLUGIN = ROOT / "plugin-docs"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    block = text.split("---\n", 2)[1]
    return yaml.safe_load(block)


def test_plugin_version_matches_package() -> None:
    manifest = _json(PLUGIN / ".claude-plugin" / "plugin.json")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["name"] == "episteme"
    assert manifest["version"] == pyproject["project"]["version"]


def test_marketplace_points_to_plugin_dir_without_version() -> None:
    marketplace = _json(ROOT / ".claude-plugin" / "marketplace.json")
    assert marketplace["name"] == "episteme"
    entries = {e["name"]: e for e in marketplace["plugins"]}
    assert set(entries) == {"episteme", "episteme-docs"}
    assert entries["episteme"]["source"] == "./plugin"
    assert entries["episteme-docs"]["source"] == "./plugin-docs"
    assert all("version" not in e for e in entries.values())


def test_docs_plugin_depends_on_episteme_and_matches_package_version() -> None:
    manifest = _json(DOCS_PLUGIN / ".claude-plugin" / "plugin.json")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["name"] == "episteme-docs"
    assert manifest["version"] == pyproject["project"]["version"]
    assert manifest["dependencies"] == ["episteme"]
    meta = _frontmatter(DOCS_PLUGIN / "skills" / "docs" / "SKILL.md")
    assert meta["name"] == "docs"


def test_antigravity_manifest_is_valid_and_matches_package_version() -> None:
    manifest = _json(PLUGIN / ".antigravity-plugin" / "plugin.json")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert manifest["name"] == "episteme"
    assert manifest["version"] == pyproject["project"]["version"]
    assert "skills" not in manifest


def test_agy_rule_has_no_frontmatter_and_fits_the_size_cap() -> None:
    path = PLUGIN / "rules" / "AGENTS.md"

    text = path.read_text(encoding="utf-8")

    assert not text.startswith("---")
    assert len(path.read_bytes()) < 24_000


@pytest.mark.parametrize("skill", ["reminder", "mantencion", "sesion"])
def test_shared_skills_load_tools_with_toolsearch_only_in_claude_code(skill: str) -> None:
    lines = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").splitlines()

    toolsearch = [line for line in lines if "ToolSearch" in line]

    assert toolsearch
    assert all("En Claude Code" in line for line in toolsearch)


SKILL_NAMES = [
    "setup", "sesion", "mantencion", "reminder", "scaffold", "agy", "copilot", "convenciones",
]


def test_skill_folders() -> None:
    folders = {p.name for p in SKILLS.iterdir() if p.is_dir()}
    assert folders == set(SKILL_NAMES)


@pytest.mark.parametrize("skill", SKILL_NAMES)
def test_skill_frontmatter_name_matches_folder(skill: str) -> None:
    meta = _frontmatter(SKILLS / skill / "SKILL.md")
    assert meta["name"] == skill
    assert isinstance(meta["description"], str)
    assert meta["description"].strip()


def test_setup_settings_has_hooks() -> None:
    settings = _json(SKILLS / "setup" / "settings.json")
    assert "hooks" in settings


@pytest.mark.parametrize(
    ("skill", "template"), [("agy", "hooks.json"), ("copilot", "episteme.json")]
)
def test_agy_and_copilot_skills_copy_their_hook_template(skill: str, template: str) -> None:
    _json(SKILLS / skill / template)
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")

    assert f"${{CLAUDE_SKILL_DIR}}/{template}" in text


def test_docs_check_body_hash_matches_episteme() -> None:
    from episteme.docs import body_hash

    script = runpy.run_path(str(DOCS_PLUGIN / "skills" / "docs" / "scripts" / "docs_check.py"))

    for text in ("# A\r\n\r\nb\r\n", "\n\n# A\n", "> ## Documentation Index\n"):
        assert script["body_hash"](text) == body_hash(text)


def test_setup_does_not_allow_docs_because_it_writes() -> None:
    allow = _json(SKILLS / "setup" / "settings.json")["permissions"]["allow"]

    assert "mcp__episteme__docs" not in allow
    assert "mcp__episteme__docs_status" not in allow


def test_extractor_agent_frontmatter() -> None:
    meta = _frontmatter(PLUGIN / "agents" / "extractor.md")

    assert meta["name"] == "extractor" and meta["model"] == "sonnet"
    assert meta["effort"] == "low" and meta["background"] is True
    assert "mcp__episteme__session" in meta["tools"]
    assert "transcript_digest.py" in (PLUGIN / "agents" / "extractor.md").read_text(
        encoding="utf-8"
    )


def test_extractor_digest_command_and_hook_share_the_digest_allow_prefix() -> None:
    prefix = runpy.run_path(str(PLUGIN / "hooks" / "digest-allow.py"))["PREFIX"]
    text = (PLUGIN / "agents" / "extractor.md").read_text(encoding="utf-8")
    (block,) = re.findall(r"```bash\n(.*?)```", text, re.DOTALL)
    hooks = _hook(_json(PLUGIN / "hooks" / "hooks.json"), "PreToolUse")
    (hook,) = [h for h in hooks if "digest-allow.py" in h["command"]]

    assert prefix + "${CLAUDE_PLUGIN_ROOT}/skills/sesion/scripts/transcript_digest.py" in block
    assert hook["if"] == f"Bash({prefix}*)"
    assert hook["command"].startswith(prefix)


def test_extractor_writes_every_session_template_section() -> None:
    from episteme.memory import TEMPLATES

    text = (PLUGIN / "agents" / "extractor.md").read_text(encoding="utf-8")

    for section in TEMPLATES["session"].sections:
        assert f"## {section}`" in text


def test_extractor_tools_are_a_yaml_list_for_agy() -> None:
    meta = _frontmatter(PLUGIN / "agents" / "extractor.md")

    assert meta["tools"] == [
        "Bash",
        "mcp__episteme__session",
        "mcp__episteme__search",
        "mcp__episteme__remember",
    ]


def _hook(settings: dict, event: str) -> list[dict]:
    return [h for entry in settings["hooks"][event] for h in entry["hooks"]]


def test_setup_hooks_drive_the_session_state_without_checkpoint() -> None:
    settings = _json(SKILLS / "setup" / "settings.json")

    [gate] = _hook(settings, "PreCompact")
    [capture] = _hook(settings, "PostCompact")
    [end] = _hook(settings, "SessionEnd")
    prompt, prompt_messages = _hook(settings, "UserPromptSubmit")
    restore, plan_restore, welcome = _hook(settings, "SessionStart")
    assert gate["input"]["action"] == "gate" and "trigger" not in gate["input"]
    assert capture["input"]["summary"] == "${compact_summary}"
    assert capture["input"]["transcript"] == "${transcript_path}"
    assert prompt["input"]["project_dir"] == "${cwd}"
    assert prompt["input"]["transcript"] == "${transcript_path}"
    stop, stop_messages = _hook(settings, "Stop")
    assert prompt_messages["input"]["mode"] == stop_messages["input"]["mode"] == "messages"
    assert stop["tool"] == "context" and stop["input"]["mode"] == "welcome"
    assert stop["input"]["prompt"] == "${last_assistant_message}"
    assert end["input"]["transcript"] == "${transcript_path}"
    assert settings["hooks"]["SessionEnd"][0]["matcher"] == "clear"
    assert restore["input"]["action"] == "restore" and restore["input"]["source"] == "${source}"
    assert plan_restore["tool"] == "plan" and plan_restore["input"]["action"] == "restore"
    assert welcome["tool"] == "context"
    tools = {h["tool"] for event in settings["hooks"] for h in _hook(settings, event)}
    assert "checkpoint" not in tools


def test_setup_registers_the_message_hooks_for_every_event_that_can_deliver() -> None:
    settings = _json(SKILLS / "setup" / "settings.json")

    for event in ("PostToolBatch", "UserPromptSubmit", "Stop"):
        messages = [h for h in _hook(settings, event) if h["input"]["mode"] == "messages"]
        [hook] = messages
        assert hook["type"] == "mcp_tool" and hook["tool"] == "context"
        assert hook["input"]["session"] == "${session_id}"
        assert hook["input"]["agent_id"] == "${agent_id}"
        assert hook["input"]["hook_event"] == "${hook_event_name}"
    assert "matcher" not in settings["hooks"]["PostToolBatch"][0]
    [prompt] = [h for h in _hook(settings, "UserPromptSubmit") if h["input"]["mode"] == "messages"]
    assert prompt["input"]["prompt"] == "${prompt}"


def test_stop_waiter_wakes_the_idle_model_with_a_four_hour_timeout() -> None:
    hooks = _json(PLUGIN / "hooks" / "hooks.json")

    [stop] = [h for group in hooks["hooks"]["Stop"] for h in group["hooks"]]
    assert stop["asyncRewake"] is True and stop["timeout"] == 14400
    assert stop["command"].startswith(
        'uv run --no-config --quiet --script "${CLAUDE_PLUGIN_ROOT}/hooks/'
    )
    assert stop["command"].endswith("episteme-hook.py\" --client claude --event Stop --wait")


def test_session_end_marks_the_exit_with_a_command_hook() -> None:
    hooks = _json(PLUGIN / "hooks" / "hooks.json")

    [group] = hooks["hooks"]["SessionEnd"]
    [hook] = group["hooks"]
    assert "matcher" not in group
    assert hook["type"] == "command" and hook["timeout"] == 5
    assert hook["command"] == (
        "uv run --no-config --no-project --python '>=3.14' python -I "
        '"${CLAUDE_PLUGIN_ROOT}/hooks/episteme-messages.py"'
    )


def test_copilot_template_marks_the_exit_on_session_end() -> None:
    hooks = _json(SKILLS / "copilot" / "episteme.json")["hooks"]

    [entry] = hooks["sessionEnd"]
    assert entry["timeoutSec"] == 30
    assert entry["bash"].endswith("--client copilot --event sessionEnd")


def test_work_state_hook_runs_on_every_session_start() -> None:
    hooks = _json(PLUGIN / "hooks" / "hooks.json")

    [group] = [
        g for g in hooks["hooks"]["SessionStart"]
        if any("work-state.py" in h["command"] for h in g["hooks"])
    ]
    [hook] = group["hooks"]
    assert group["matcher"] == "startup|resume|clear|compact"
    assert hook["timeout"] == 15
    assert hook["command"] == (
        "uv run --no-config --no-project --python '>=3.14' python -I "
        '"${CLAUDE_PLUGIN_ROOT}/hooks/work-state.py"'
    )
    assert (PLUGIN / "hooks" / "work-state.py").is_file()


EDIT_MATCHER = (
    "Edit|Write|mcp__serena__replace_.*|mcp__serena__insert_.*|mcp__serena__delete_lines"
    "|mcp__serena__rename_symbol|mcp__serena__safe_delete_symbol"
)


@pytest.mark.parametrize(
    ("tool", "matches"),
    [
        ("Edit", True),
        ("Write", True),
        ("mcp__serena__replace_symbol_body", True),
        ("mcp__serena__insert_after_symbol", True),
        ("mcp__serena__rename_symbol", True),
        ("Read", False),
        ("mcp__serena__find_symbol", False),
        ("mcp__serena__get_symbols_overview", False),
    ],
)
def test_constraints_hook_runs_only_before_editing_tools(tool: str, matches: bool) -> None:
    settings = _json(SKILLS / "setup" / "settings.json")
    [matcher] = [
        e["matcher"]
        for e in settings["hooks"]["PreToolUse"]
        if any(h.get("input", {}).get("mode") == "constraints" for h in e["hooks"])
    ]

    assert matcher == EDIT_MATCHER
    assert bool(re.fullmatch(matcher, tool)) is matches


def test_setup_copies_the_plan_on_exit_plan_mode_and_restores_it() -> None:
    settings = _json(SKILLS / "setup" / "settings.json")
    entries = {e.get("matcher"): e["hooks"] for e in settings["hooks"]["PreToolUse"]}

    [save] = entries["ExitPlanMode"]
    [constraints] = entries[EDIT_MATCHER]
    restore = _hook(settings, "SessionStart")[1]
    assert save["type"] == "mcp_tool" and save["tool"] == "plan"
    assert save["input"] == {
        "action": "save",
        "plan": "${tool_input.plan}",
        "plan_path": "${tool_input.planFilePath}",
        "session": "${session_id}",
        "project_dir": "${cwd}",
        "hook_event": "${hook_event_name}",
    }
    assert constraints["tool"] == "context"
    assert constraints["input"]["mode"] == "constraints"
    assert restore["input"] == {
        "action": "restore",
        "source": "${source}",
        "project_dir": "${cwd}",
        "session": "${session_id}",
        "hook_event": "${hook_event_name}",
    }
    assert settings["hooks"]["SessionStart"][0]["matcher"] == "compact|clear"
    assert "mcp__episteme__plan" in settings["permissions"]["allow"]


def test_setup_allows_session_and_no_bash_rule() -> None:
    allow = _json(SKILLS / "setup" / "settings.json")["permissions"]["allow"]

    assert "mcp__episteme__session" in allow and "mcp__episteme__remember" not in allow
    assert not [rule for rule in allow if rule.startswith("Bash(")]


def test_setup_leaves_the_digest_script_to_the_plugin_hook() -> None:
    text = (SKILLS / "setup" / "SKILL.md").read_text(encoding="utf-8")

    assert "<SESION_SCRIPT>" not in text
    assert "plugin/hooks/digest-allow.py" in text
    assert "quítalas" in text
