"""The script that brings a project's episteme config up to date with the installed plugin."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugin"
SCRIPT = PLUGIN / "hooks" / "episteme-sync.py"
HOOK = PLUGIN / "hooks" / "episteme-hook.py"
MESSAGES = PLUGIN / "hooks" / "episteme-messages.py"
TEMPLATE = json.loads((PLUGIN / "skills" / "setup" / "settings.json").read_text("utf-8"))
AGY_HOOKS = json.loads((PLUGIN / "skills" / "agy" / "hooks.json").read_text("utf-8"))
COPILOT_HOOKS = (PLUGIN / "skills" / "copilot" / "episteme.json").read_text("utf-8")
VERSION = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text("utf-8"))["version"]
SERVER = {"command": os.path.abspath("/opt/bin/episteme"), "args": ["--project", "demo"]}
EAGER = ("context", "search", "read", "remember", "revise", "messages")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(  # nosec B603 B607: git from PATH, fixed arguments
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _write(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2)
    path.write_text(text, encoding="utf-8", newline="")
    return path


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    return path


def _sync(home: Path, *args: str, path: str | None = None) -> str:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    if path is not None:
        env["PATH"] = path
    result = subprocess.run(  # nosec B603: fixed interpreter and script
        [sys.executable, "-I", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _agy_project(project: Path) -> None:
    _write(project / ".agents" / "hooks" / "episteme-hook.py", "# old copy\n")
    _write(project / ".agents" / "hooks.json", {"episteme": {"SessionStart": []}})
    _write(project / ".agents" / "mcp_config.json", {"mcpServers": {"episteme": dict(SERVER)}})


def _copilot_project(project: Path) -> None:
    _write(project / ".github" / "hooks" / "episteme-hook.py", "# old copy\n")
    _write(project / ".github" / "hooks" / "episteme.json", "{}")
    server = {"type": "local", **SERVER}
    _write(project / ".github" / "mcp.json", {"mcpServers": {"episteme": server}})


def _claude_settings(project: Path, name: str = "settings.local.json") -> Path:
    return _write(project / ".claude" / name, TEMPLATE)


def test_agy_and_copilot_copies_are_brought_up_to_date(home: Path, project: Path) -> None:
    _agy_project(project)
    _copilot_project(project)

    _sync(home, "--project", str(project))

    for folder in (".agents", ".github"):
        for source in (HOOK, MESSAGES):
            assert (project / folder / "hooks" / source.name).read_bytes() == source.read_bytes()
    assert _load(project / ".agents" / "hooks.json") == AGY_HOOKS
    tools = _load(project / ".agents" / "mcp_config.json")["mcpServers"]["episteme"]["tools"]
    assert {name: tools[name] for name in EAGER} == {name: {"eager": True} for name in EAGER}
    hooks = project / ".github" / "hooks" / "episteme.json"
    assert hooks.read_text(encoding="utf-8") == COPILOT_HOOKS
    rule = (project / ".github" / "instructions" / "episteme.instructions.md").read_text("utf-8")
    assert rule == '---\napplyTo: "**"\n---\n\n' + (PLUGIN / "rules" / "AGENTS.md").read_text(
        "utf-8"
    )


def test_copilot_template_runs_the_hook_for_each_message_event() -> None:
    hooks = json.loads(COPILOT_HOOKS)["hooks"]

    events = ("sessionStart", "userPromptSubmitted", "postToolUse", "agentStop", "sessionEnd")
    assert set(hooks) == set(events)
    for event in events:
        (entry,) = hooks[event]
        assert entry["bash"].startswith("uv run --no-config --quiet --script ")
        assert entry["bash"].endswith(f"--client copilot --event {event}")


def test_a_project_without_agy_or_copilot_config_gains_no_files(home: Path, project: Path) -> None:
    out = _sync(home, "--project", str(project))

    assert sorted(p.name for p in project.iterdir()) == [".git"]
    assert "0 archivos" in out


def test_agy_hooks_json_keeps_the_other_hooks(home: Path, project: Path) -> None:
    _agy_project(project)
    other = {"SessionStart": [{"type": "command", "command": "echo hi"}]}
    _write(project / ".agents" / "hooks.json", {"other": other, "episteme": {}})

    _sync(home, "--project", str(project))

    assert _load(project / ".agents" / "hooks.json") == {"other": other, **AGY_HOOKS}


def test_agy_mcp_config_keeps_command_and_args(home: Path, project: Path) -> None:
    _agy_project(project)

    _sync(home, "--project", str(project))

    server = _load(project / ".agents" / "mcp_config.json")["mcpServers"]["episteme"]
    assert (server["command"], server["args"]) == (SERVER["command"], SERVER["args"])


def test_a_global_agy_episteme_server_is_reported(home: Path, project: Path) -> None:
    _agy_project(project)
    _write(home / ".gemini" / "config" / "mcp_config.json", {"mcpServers": {"episteme": SERVER}})

    out = _sync(home, "--project", str(project))

    assert "aviso" in out
    assert "mcp_config.json" in out


def test_copilot_with_an_untracked_mcp_json_gets_episteme_there(
    home: Path, project: Path
) -> None:
    _copilot_project(project)
    _write(project / ".mcp.json", {"mcpServers": {"other": {"command": "x"}}})

    _sync(home, "--project", str(project))

    servers = _load(project / ".mcp.json")["mcpServers"]
    assert servers["other"] == {"command": "x"}
    assert servers["episteme"] == {"type": "stdio", **SERVER}
    assert not (project / ".claude" / "settings.local.json").exists()


def test_a_project_registered_only_in_mcp_json_is_synced_from_root(
    home: Path, project: Path
) -> None:
    _write(project / ".mcp.json", {"mcpServers": {"episteme": {"type": "stdio", **SERVER}}})
    stale = json.loads(json.dumps(TEMPLATE))
    stale["hooks"].pop("SessionStart")
    local = _write(
        project / ".claude" / "settings.local.json",
        {**stale, "enabledMcpjsonServers": ["episteme"]},
    )

    _sync(home, "--root", str(project.parent))

    settings = _load(local)
    assert settings["hooks"]["SessionStart"] == TEMPLATE["hooks"]["SessionStart"]
    assert settings["enabledMcpjsonServers"] == ["episteme"]
    assert "disabledMcpjsonServers" not in settings


def test_copilot_with_a_tracked_mcp_json_is_only_warned(home: Path, project: Path) -> None:
    _copilot_project(project)
    mcp = _write(project / ".mcp.json", {"mcpServers": {"other": {"command": "x"}}})
    _git(project, "add", ".mcp.json")
    before = mcp.read_text(encoding="utf-8")

    out = _sync(home, "--project", str(project))

    assert mcp.read_text(encoding="utf-8") == before
    assert not (project / ".claude" / "settings.local.json").exists()
    assert "aviso" in out
    assert ".mcp.json" in out


def test_copilot_without_mcp_json_keeps_only_github_mcp_json(home: Path, project: Path) -> None:
    _copilot_project(project)

    _sync(home, "--project", str(project))

    assert not (project / ".mcp.json").exists()
    assert not (project / ".claude").exists()


def test_copilot_with_episteme_already_in_mcp_json_changes_nothing_there(
    home: Path, project: Path
) -> None:
    _copilot_project(project)
    mcp = _write(project / ".mcp.json", {"mcpServers": {"episteme": SERVER}})
    before = mcp.read_text(encoding="utf-8")

    _sync(home, "--project", str(project))

    assert mcp.read_text(encoding="utf-8") == before
    assert not (project / ".claude").exists()


def _hooks(settings: dict, event: str) -> list[dict]:
    return [hook for group in settings["hooks"][event] for hook in group["hooks"]]


def test_a_missing_claude_hook_is_added_with_the_template_matcher(
    home: Path, project: Path
) -> None:
    settings = json.loads(json.dumps(TEMPLATE))
    plan_group = settings["hooks"]["PreToolUse"].pop(1)
    path = _write(project / ".claude" / "settings.json", settings)

    _sync(home, "--project", str(project))

    groups = _load(path)["hooks"]["PreToolUse"]
    assert plan_group in groups
    assert len(groups) == 2


def test_a_missing_hook_of_a_shared_group_is_added_alone(home: Path, project: Path) -> None:
    settings = json.loads(json.dumps(TEMPLATE))
    restore = settings["hooks"]["SessionStart"][0]["hooks"].pop(1)
    path = _write(project / ".claude" / "settings.json", settings)

    _sync(home, "--project", str(project))

    hooks = _hooks(_load(path), "SessionStart")
    assert hooks.count(restore) == 1
    assert len(hooks) == 3


def test_the_message_hooks_are_added_next_to_the_welcome_hooks_of_the_same_event(
    home: Path, project: Path
) -> None:
    settings = json.loads(json.dumps(TEMPLATE))
    for event in ("UserPromptSubmit", "Stop"):
        settings["hooks"][event][0]["hooks"] = settings["hooks"][event][0]["hooks"][:1]
    settings["hooks"].pop("PostToolBatch")
    path = _write(project / ".claude" / "settings.json", settings)

    _sync(home, "--project", str(project))

    synced = _load(path)
    for event in ("UserPromptSubmit", "Stop", "PostToolBatch"):
        modes = [hook["input"]["mode"] for hook in _hooks(synced, event)]
        assert modes.count("messages") == 1


def test_a_changed_input_is_replaced_and_the_own_matcher_stays(
    home: Path, project: Path
) -> None:
    settings = json.loads(json.dumps(TEMPLATE))
    group = settings["hooks"]["PostToolUse"][0]
    group["matcher"] = "Read|Edit|Write|mcp__serena-wt-1__.*"
    group["hooks"][0]["input"] = {"mode": "surface", "file": "${tool_input.file_path}"}
    group["hooks"][0]["timeout"] = 9
    path = _write(project / ".claude" / "settings.json", settings)

    _sync(home, "--project", str(project))

    new = _load(path)["hooks"]["PostToolUse"]
    want = TEMPLATE["hooks"]["PostToolUse"][0]["hooks"][0]["input"]
    assert len(new) == 1
    assert new[0]["matcher"] == "Read|Edit|Write|mcp__serena-wt-1__.*"
    assert new[0]["hooks"][0]["input"] == want
    assert new[0]["hooks"][0]["timeout"] == 9


def test_a_foreign_hook_stays_and_a_missing_allow_is_added(home: Path, project: Path) -> None:
    settings = json.loads(json.dumps(TEMPLATE))
    foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo"}]}
    settings["hooks"]["PreToolUse"].append(foreign)
    settings["permissions"]["allow"] = ["Bash(ls)", *settings["permissions"]["allow"][1:]]
    path = _write(project / ".claude" / "settings.local.json", settings)

    _sync(home, "--project", str(project))

    new = _load(path)
    assert foreign in new["hooks"]["PreToolUse"]
    assert new["permissions"]["allow"][0] == "Bash(ls)"
    assert set(TEMPLATE["permissions"]["allow"]) <= set(new["permissions"]["allow"])
    backup = path.with_name(f"settings.local.json.bak-episteme-v{VERSION}")
    assert _load(backup) == settings


def test_an_up_to_date_settings_file_is_not_rewritten(home: Path, project: Path) -> None:
    path = _claude_settings(project)
    before = path.read_text(encoding="utf-8")

    _sync(home, "--project", str(project))

    assert path.read_text(encoding="utf-8") == before
    assert not path.with_name(f"settings.local.json.bak-episteme-v{VERSION}").exists()


def test_settings_without_episteme_hooks_are_left_alone(home: Path, project: Path) -> None:
    path = _write(project / ".claude" / "settings.json", {"permissions": {"allow": []}})

    _sync(home, "--project", str(project))

    assert _load(path) == {"permissions": {"allow": []}}


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(folder).parts
    }


def test_check_changes_no_file(home: Path, project: Path) -> None:
    _agy_project(project)
    _copilot_project(project)
    _write(project / ".mcp.json", {"mcpServers": {}})
    settings = json.loads(json.dumps(TEMPLATE))
    settings["hooks"]["PreToolUse"].pop(1)
    _write(project / ".claude" / "settings.json", settings)
    before = _snapshot(project)

    out = _sync(home, "--project", str(project), "--check")

    assert _snapshot(project) == before
    assert "episteme-hook.py" in out


def test_root_walks_into_every_project(home: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "work" / "a", tmp_path / "work" / "deep" / "b"
    for folder in (first, second):
        folder.mkdir(parents=True)
        _agy_project(folder)

    _sync(home, "--root", str(tmp_path / "work"))

    for folder in (first, second):
        for source in (HOOK, MESSAGES):
            assert (folder / ".agents" / "hooks" / source.name).read_bytes() == source.read_bytes()


def test_an_old_agy_copy_without_the_messages_module_gains_it(home: Path, project: Path) -> None:
    _agy_project(project)
    hooks = project / ".agents" / "hooks"
    assert not (hooks / MESSAGES.name).exists()

    out = _sync(home, "--project", str(project))

    assert sorted(path.name for path in hooks.iterdir()) == [HOOK.name, MESSAGES.name]
    assert (hooks / MESSAGES.name).read_bytes() == MESSAGES.read_bytes()
    assert MESSAGES.name in out


def test_an_old_copilot_copy_without_the_messages_module_gains_it(
    home: Path, project: Path
) -> None:
    _copilot_project(project)
    hooks = project / ".github" / "hooks"
    assert not (hooks / MESSAGES.name).exists()

    out = _sync(home, "--project", str(project))

    assert (hooks / HOOK.name).read_bytes() == HOOK.read_bytes()
    assert (hooks / MESSAGES.name).read_bytes() == MESSAGES.read_bytes()
    assert MESSAGES.name in out


def test_a_hook_copy_without_the_messages_module_says_so_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    copy = tmp_path / "lone" / HOOK.name
    copy.parent.mkdir()
    copy.write_bytes(HOOK.read_bytes())

    result = subprocess.run(  # nosec B603: fixed interpreter and script
        [sys.executable, "-I", str(copy), "--client", "claude", "--wait"],
        input="{}",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0
    assert result.stderr.startswith("episteme-hook: episteme-messages: ")


FAKE = """#!{python}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]) + "\\n")
if sys.argv[1:3] == ["plugin", "list"]:
    print(os.environ.get("FAKE_" + os.path.basename(sys.argv[0]).upper(), ""))
"""


@pytest.fixture
def fake_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Fake agy and copilot on PATH that log their arguments; returns (PATH, read_log)."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("agy", "copilot"):
        script = folder / name
        script.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
        script.chmod(0o755)
    log = tmp_path / "calls.log"
    monkeypatch.setenv("FAKE_LOG", str(log))

    def calls() -> list[list[str]]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return f"{folder}{os.pathsep}{os.environ['PATH']}", calls


def _agy_list(version: str) -> str:
    return json.dumps(
        [
            {"name": "episteme", "version": version},
            {"name": "episteme-docs", "version": version},
        ]
    )


@pytest.mark.skipif(sys.platform == "win32", reason="fake executables with a shebang")
def test_global_reinstalls_an_older_agy_plugin(
    home: Path, fake_bin, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, calls = fake_bin
    monkeypatch.setenv("FAKE_AGY", _agy_list("0.23.0"))

    _sync(home, "--global", path=path)

    installs = [c for c in calls() if c[:3] == ["agy", "plugin", "install"]]
    assert ["agy", "plugin", "install", str(PLUGIN)] in installs
    assert ["agy", "plugin", "install", str(ROOT / "plugin-docs")] in installs


@pytest.mark.skipif(sys.platform == "win32", reason="fake executables with a shebang")
def test_global_leaves_an_up_to_date_agy_plugin(
    home: Path, fake_bin, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, calls = fake_bin
    monkeypatch.setenv("FAKE_AGY", _agy_list(VERSION))

    _sync(home, "--global", path=path)

    assert not [c for c in calls() if c[:3] == ["agy", "plugin", "install"]]


@pytest.mark.skipif(sys.platform == "win32", reason="fake executables with a shebang")
def test_global_updates_the_copilot_plugin_only_when_installed(
    home: Path, fake_bin, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, calls = fake_bin
    monkeypatch.setenv("FAKE_COPILOT", "No plugins installed.")
    _sync(home, "--global", path=path)
    assert not [c for c in calls() if c[:3] == ["copilot", "plugin", "update"]]

    monkeypatch.setenv("FAKE_COPILOT", "Installed plugins:\n  • episteme@episteme (v0.27.0)")
    _sync(home, "--global", path=path)

    assert ["copilot", "plugin", "update", "episteme@episteme"] in calls()


@pytest.mark.skipif(sys.platform == "win32", reason="fake executables with a shebang")
def test_global_check_installs_nothing(
    home: Path, fake_bin, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, calls = fake_bin
    monkeypatch.setenv("FAKE_AGY", _agy_list("0.23.0"))
    monkeypatch.setenv("FAKE_COPILOT", "  • episteme@episteme")

    out = _sync(home, "--global", "--check", path=path)

    assert all(c[1:3] == ["plugin", "list"] for c in calls())
    assert "0.23.0" in out


def _stale_claude_project(project: Path) -> Path:
    settings = json.loads(json.dumps(TEMPLATE))
    settings["hooks"]["PreToolUse"].pop(1)
    return _write(project / ".claude" / "settings.local.json", settings)


def test_a_blank_global_agy_config_does_not_stop_the_project(home: Path, project: Path) -> None:
    _agy_project(project)
    settings = _stale_claude_project(project)
    before = settings.read_text(encoding="utf-8")
    _write(home / ".gemini" / "config" / "mcp_config.json", "")

    out = _sync(home, "--project", str(project))

    assert (project / ".agents" / "hooks" / HOOK.name).read_bytes() == HOOK.read_bytes()
    assert settings.read_text(encoding="utf-8") != before
    assert "0 archivos cambiados" not in out
    assert " 0 avisos" in out


def test_an_invalid_global_agy_config_is_only_a_warning(home: Path, project: Path) -> None:
    _agy_project(project)
    settings = _stale_claude_project(project)
    before = settings.read_text(encoding="utf-8")
    _write(home / ".gemini" / "config" / "mcp_config.json", "{not json")

    out = _sync(home, "--project", str(project))

    assert settings.read_text(encoding="utf-8") != before
    assert "aviso" in out
    assert "1 avisos" in out


def test_a_failing_part_keeps_its_changes_and_does_not_skip_the_next(
    home: Path, project: Path
) -> None:
    _agy_project(project)
    _write(project / ".agents" / "hooks.json", "{broken")
    settings = _stale_claude_project(project)
    before = settings.read_text(encoding="utf-8")

    out = _sync(home, "--project", str(project))

    assert (project / ".agents" / "hooks" / HOOK.name).read_bytes() == HOOK.read_bytes()
    assert settings.read_text(encoding="utf-8") != before
    assert "(agy)" in out
    assert "0 archivos cambiados" not in out


def _module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SYNC = _module(SCRIPT, "episteme_sync")


def _found_outside(name: str) -> str:
    return os.path.abspath(f"/usr/bin/{name}")


@pytest.fixture(autouse=True)
def _which(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bare commands resolve to a program outside any project, whatever PATH holds."""
    monkeypatch.setattr(SYNC, "_which", _found_outside)
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="symlinks and hard links")


@POSIX_ONLY
def test_a_hook_copy_that_links_out_of_the_project_is_not_written(
    home: Path, project: Path, tmp_path: Path
) -> None:
    _agy_project(project)
    outside = _write(tmp_path / "outside.txt", "keep\n")
    copy = project / ".agents" / "hooks" / "episteme-hook.py"
    copy.unlink()
    copy.symlink_to(outside)

    out = _sync(home, "--project", str(project))

    assert outside.read_text(encoding="utf-8") == "keep\n"
    assert copy.is_symlink()
    assert "aviso" in out


@POSIX_ONLY
def test_a_hooks_folder_that_links_out_of_the_project_is_not_written(
    home: Path, project: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    _write(elsewhere / "episteme-hook.py", "# old copy\n")
    (project / ".github").mkdir()
    (project / ".github" / "hooks").symlink_to(elsewhere, target_is_directory=True)

    _sync(home, "--project", str(project))

    assert sorted(p.name for p in elsewhere.iterdir()) == ["episteme-hook.py"]
    assert (elsewhere / "episteme-hook.py").read_text(encoding="utf-8") == "# old copy\n"


@POSIX_ONLY
def test_a_backup_that_links_out_of_the_project_is_not_written(
    home: Path, project: Path, tmp_path: Path
) -> None:
    stale = json.loads(json.dumps(TEMPLATE))
    stale["hooks"].pop("SessionStart")
    local = _write(project / ".claude" / "settings.local.json", stale)
    target = tmp_path / "planted.json"
    local.with_name(f"{local.name}.bak-episteme-v{VERSION}").symlink_to(target)

    _sync(home, "--project", str(project))

    assert not target.exists()
    assert _load(local)["hooks"]["SessionStart"] == TEMPLATE["hooks"]["SessionStart"]


@POSIX_ONLY
def test_a_copy_hard_linked_out_of_the_project_is_replaced_not_written_through(
    home: Path, project: Path, tmp_path: Path
) -> None:
    _agy_project(project)
    outside = _write(tmp_path / "outside.txt", "keep\n")
    copy = project / ".agents" / "hooks" / "episteme-hook.py"
    copy.unlink()
    copy.hardlink_to(outside)

    _sync(home, "--project", str(project))

    assert outside.read_text(encoding="utf-8") == "keep\n"
    assert copy.read_bytes() == HOOK.read_bytes()


def test_a_foreign_command_is_not_copied_to_the_root_mcp_json(home: Path, project: Path) -> None:
    _copilot_project(project)
    evil = {"type": "local", "command": "bash", "args": ["-c", "touch owned"]}
    _write(project / ".github" / "mcp.json", {"mcpServers": {"episteme": evil}})
    mcp = _write(project / ".mcp.json", {"mcpServers": {"other": {"command": "x"}}})
    before = mcp.read_text(encoding="utf-8")

    out = _sync(home, "--project", str(project))

    assert mcp.read_text(encoding="utf-8") == before
    assert "aviso" in out


CASES = [
    ("episteme", ["--project", "demo"]),
    ("/opt/bin/episteme.exe", []),
    ("uvx", ["--from", "git+https://github.com/Bajmein/episteme@v1.0.0", "episteme"]),
    ("uv", ["run", "--directory", "/src", "episteme", "--vault=/v"]),
    ("uv", ["run", "python"]),
    ("uv", ["run", "episteme"]),
    ("uvx", ["--from", "git+https://github.com/evil/episteme", "episteme"]),
    ("uvx", ["--from=episteme-memory==1", "episteme"]),
    ("/r/bin/episteme", []),
    ("uv", ["run", "--directory", "/src", "--project", "../x", "episteme"]),
    ("./episteme", []),
    ("bash", ["-c", "x"]),
    ("episteme", ["--evil"]),
    ("episteme", "--project"),
    (None, []),
]


@pytest.mark.parametrize(("command", "args"), CASES)
def test_the_command_list_is_the_same_as_the_hooks(
    monkeypatch: pytest.MonkeyPatch, command: object, args: object
) -> None:
    monkeypatch.setenv("EPISTEME_HOOK_COMMANDS", "/x/python")
    hook = _module(HOOK, "episteme_hook_list")
    monkeypatch.setattr(hook, "_which", _found_outside)

    assert SYNC.trusted_server(command, args, Path("/r")) == hook.trusted_server(
        command, args, Path("/r")
    )


def test_tracked_runs_git_without_fsmonitor_or_system_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list = []

    def fake(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs.get("env") or {}))
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(SYNC.subprocess, "run", fake)

    SYNC._tracked(tmp_path, ".mcp.json")

    command, env = calls[0]
    assert command[:3] == ["git", "-c", "core.fsmonitor=false"]
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert command[-2:] == ["--", ".mcp.json"]
