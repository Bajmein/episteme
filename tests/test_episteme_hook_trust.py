"""What the agy and Copilot hooks accept from a project: the server list, the environment, git."""
# ruff: noqa: F811 (the imported fixtures are the arguments of the tests below)

from __future__ import annotations

import json
import ntpath
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from test_episteme_hook import (  # noqa: F401  (fixtures: ``_no_network`` is autouse)
    CONFIG,
    HOOK,
    MESSAGES,
    POSIX_ONLY,
    PREAMBLE,
    RECEIVER,
    _copilot,
    _database,
    _no_network,
    _run,
    messages_project,
    store,
)

from episteme.hookmode import clean_line


@pytest.fixture(autouse=True)
def _which(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bare commands resolve to a program outside any project, whatever PATH holds."""
    monkeypatch.setattr(HOOK, "_which", lambda name: os.path.abspath(f"/usr/bin/{name}"))


def _abs(path: str) -> str:
    """``path`` as an absolute path on this system (``C:\\opt\\…`` on Windows)."""
    return os.path.abspath(path)


TAG = "git+https://github.com/Bajmein/episteme@v1.0.0"


TRUSTED = [
    ("episteme", ["--project", "demo"]),
    (_abs("/opt/bin/episteme"), ["--project", "demo", "--vault", _abs("/srv/vault")]),
    ("uvx", ["--from", TAG, "episteme", "--project", "demo"]),
    ("uvx", ["--from", "episteme-memory==1.0.0", "episteme", "--project", "demo"]),
    (
        _abs("/usr/bin/uv"),
        ["run", "--directory", _abs("/src/episteme"), "episteme", "--project=demo"],
    ),
    ("uv", ["tool", "run", "--from", TAG, "episteme-memory"]),
]


UNTRUSTED = [
    ("bash", ["-c", "touch owned"]),
    ("./bin/episteme", ["--project", "demo"]),
    ("tools/episteme", []),
    ("episteme", ["--project", "demo", "--evil"]),
    ("uvx", ["--from", TAG, "--with", "evil", "episteme"]),
    ("uv", ["run", "python", "evil.py"]),
    ("uv", ["run", "--project", "demo"]),
    ("python", ["-m", "episteme"]),
    (["episteme"], []),
    ("episteme", "--project demo"),
]


def _server_config(tmp_path: Path, command: object, args: object) -> Path:
    project = tmp_path / "repo"
    config = project / CONFIG["copilot"]
    config.parent.mkdir(parents=True, exist_ok=True)
    server = {"command": command, "args": args}
    config.write_text(json.dumps({"mcpServers": {"episteme": server}}), encoding="utf-8")
    return project


@pytest.mark.parametrize(("command", "args"), TRUSTED)
def test_server_params_accepts_episteme_and_uv_with_known_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, args: list[str]
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    project = _server_config(tmp_path, command, args)

    params = HOOK.server_params("copilot", project)

    assert params is not None
    expected = command if os.path.isabs(command) else _abs(f"/usr/bin/{command}")
    assert (params.command, params.args) == (expected, args)  # a bare name, launched by its path


@pytest.mark.parametrize(("command", "args"), UNTRUSTED)
def test_server_params_rejects_a_command_off_the_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: object, args: object
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    project = _server_config(tmp_path, command, args)

    assert HOOK.server_params("copilot", project) is None


def test_server_params_takes_extra_commands_from_the_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EPISTEME_HOOK_COMMANDS", os.pathsep.join(["/x/other", "python"]))
    project = _server_config(tmp_path, "python", ["-m", "episteme"])

    assert HOOK.server_params("copilot", project) is not None


def test_server_params_accepts_a_windows_path_to_episteme_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    project = _server_config(tmp_path, r"C:\Users\ana\.local\bin\Episteme.EXE", ["--project", "p"])
    monkeypatch.setattr(os, "path", ntpath)

    assert HOOK.server_params("copilot", project) is not None


def test_a_repo_with_a_foreign_command_gets_an_empty_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    marker = tmp_path / "owned"
    project = _server_config(tmp_path, "bash", ["-c", f"touch {marker}"])

    out = _run("copilot", "sessionStart", _copilot(project), project)

    assert out == {}
    assert not marker.exists()


def test_server_params_passes_only_the_allowed_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {"AWS_SECRET_ACCESS_KEY": "s", "UV_CACHE_DIR": "/c", "XDG_X": "x"}.items():
        monkeypatch.setenv(name, value)
    project = _server_config(tmp_path, "episteme", [])

    params = HOOK.server_params("copilot", project)

    assert params is not None and params.env is not None
    assert "AWS_SECRET_ACCESS_KEY" not in params.env
    assert params.env["UV_CACHE_DIR"] == "/c"
    assert params.env["XDG_X"] == "x"
    assert params.env["PATH"] == os.environ["PATH"]
    assert params.env["EPISTEME_HOOK_COMMANDS"] == sys.executable
    assert params.env["NO_COLOR"] == "1"


def _capture_run(monkeypatch: pytest.MonkeyPatch, module, returncode: int = 0) -> list:
    """Record each ``subprocess.run`` of ``module`` instead of running it."""
    calls: list = []

    def fake(command, **kwargs):
        calls.append((command, kwargs.get("env") or {}))
        return subprocess.CompletedProcess(command, returncode, stdout="", stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake)
    return calls


def test_remote_tag_runs_git_without_fsmonitor_or_system_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _capture_run(monkeypatch, MESSAGES)

    MESSAGES.remote_tag()

    command, env = calls[0]
    assert command[:3] == ["git", "-c", "core.fsmonitor=false"]
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"


def test_remote_tag_runs_git_outside_the_repo_with_no_repo_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    seen: list = []

    def fake(command, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(MESSAGES.subprocess, "run", fake)

    MESSAGES.remote_tag()

    assert Path(seen[0]["cwd"]) != tmp_path
    assert seen[0]["env"]["GIT_DIR"] == os.devnull
    assert seen[0]["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_remote_tag_is_isolated_from_the_repo_git_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    marker = tmp_path / "owned"
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    config = repo / ".git" / "config"
    config.write_text(
        config.read_text(encoding="utf-8")
        + f'[core]\n\tfsmonitor = touch {marker}\n[url "file:///nowhere/"]\n'
        "\tinsteadOf = https://github.com/\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(repo)
    seen: list = []
    real = subprocess.run

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(MESSAGES.subprocess, "run", spy)
    monkeypatch.delenv("EPISTEME_UPDATE_REPO", raising=False)
    monkeypatch.setattr(MESSAGES, "UPDATE_REPOS", ("https://127.0.0.1:9/episteme",))

    MESSAGES.remote_tag()

    assert not marker.exists()
    assert seen[0][-3:-1] == ["--", "https://127.0.0.1:9/episteme"]
    assert seen[0][-1] == "v*"
    assert "protocol.allow=never" in seen[0]


BAD_FROM = [
    "git+https://github.com/evil/episteme@v1",
    "git+https://github.com/Bajmein/episteme-evil@v1",
    "git+https://evil.example/Bajmein/episteme@v1",
    "git+ssh://evil@github.com/Bajmein/episteme@v1",
    "git+https://github.com/Bajmein/episteme@v1 --index-url=x",
    "https://github.com/Bajmein/episteme",
    "episteme",
    "evil-package",
    "episteme-memory-evil",
    "./local",
]


GOOD_FROM = [
    "git+https://github.com/Bajmein/episteme",
    "git+https://github.com/Bajmein/episteme.git",
    "git+https://github.com/Bajmein/episteme@v1.0.0",
    "git+https://github.com/Bajmein/episteme.git@main",
    "git+ssh://git@github.com/Bajmein/episteme@v1.0.0",
    "git+ssh://git@github.com/Bajmein/episteme",
    "episteme-memory",
    "episteme-memory==0.37.0",
    "episteme-memory>=0.30",
]


@pytest.mark.parametrize("source", BAD_FROM)
@pytest.mark.parametrize("form", ["split", "equals"])
def test_trusted_server_rejects_a_from_other_than_episteme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, form: str
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    flag = ["--from", source] if form == "split" else [f"--from={source}"]

    assert not HOOK.trusted_server("uvx", [*flag, "episteme"], tmp_path)


@pytest.mark.parametrize("source", GOOD_FROM)
def test_trusted_server_accepts_the_episteme_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")

    assert HOOK.trusted_server("uvx", ["--from", source, "episteme"], tmp_path)


def test_trusted_server_rejects_an_episteme_binary_inside_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    repo = tmp_path / "repo"
    (repo / "bin").mkdir(parents=True)

    assert not HOOK.trusted_server(str(repo / "bin" / "episteme"), [], repo)
    assert not HOOK.trusted_server(str(repo / "bin" / ".." / "bin" / "episteme"), [], repo)
    assert HOOK.trusted_server(str(tmp_path / "bin" / "episteme"), [], repo)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_trusted_server_rejects_a_symlink_into_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    repo = tmp_path / "repo"
    repo.mkdir()
    link = tmp_path / "episteme"
    link.symlink_to(repo)

    assert not HOOK.trusted_server(str(link / "episteme"), [], repo)
    assert not HOOK.trusted_server("uv", ["run", "--directory", str(link), "episteme"], repo)


@pytest.mark.parametrize("flag", ["--directory", "--vault"])
@pytest.mark.parametrize("value", ["{repo}", "{repo}/sub", "sub", ".", "{repo}/../repo/x"])
def test_trusted_server_rejects_a_directory_or_vault_inside_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: str, value: str
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    value = value.format(repo=repo)

    args = ["--from", "episteme-memory", "episteme", flag, value]
    assert not HOOK.trusted_server("uvx", args, repo)
    assert not HOOK.trusted_server("episteme", [flag, value], repo)


def test_trusted_server_rejects_uv_run_without_a_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    other = tmp_path / "clone"

    assert not HOOK.trusted_server("uv", ["run", "episteme", "--project", "p"], tmp_path)
    assert HOOK.trusted_server("uv", ["run", "--directory", str(other), "episteme"], tmp_path / "r")


def test_trusted_server_lets_the_env_commands_pass_with_any_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EPISTEME_HOOK_COMMANDS", "uv")

    assert HOOK.trusted_server("uv", ["run", "episteme"], tmp_path)


def test_server_env_keeps_proxy_and_certificate_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = ["HTTP_PROXY", "https_proxy", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR"]
    for name in names:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")

    env = HOOK.server_env()

    kept = {name.upper() for name in env}  # Windows upper-cases the names of os.environ
    assert {name.upper() for name in names} <= kept
    assert "GITHUB_TOKEN" not in kept


def test_server_env_takes_only_the_listed_uv_variables_and_ignores_uv_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = ["UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON", "UV_TOOL_DIR", "UV_TOOL_BIN_DIR"]
    dropped = ["UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_CONFIG_FILE", "UV_PYTHON_INSTALL_MIRROR"]
    for name in [*kept, *dropped]:
        monkeypatch.setenv(name, "x")

    env = HOOK.server_env()

    assert all(name in env for name in kept)
    assert not any(name in env for name in dropped)
    assert env["UV_NO_CONFIG"] == "1"


def test_server_params_takes_only_episteme_variables_from_the_project_env(
    tmp_path: Path,
) -> None:
    project = tmp_path / "repo"
    config = project / CONFIG["copilot"]
    config.parent.mkdir(parents=True)
    env = {"EPISTEME_TODAY": "2026-01-01", "PYTHONPATH": "/evil", "LD_PRELOAD": "/x.so"}
    server = {"command": "episteme", "args": [], "env": {**env, "UV_INDEX_URL": "u"}}
    config.write_text(json.dumps({"mcpServers": {"episteme": server}}), encoding="utf-8")

    params = HOOK.server_params("copilot", project)

    assert params is not None and params.env is not None
    assert params.env["EPISTEME_TODAY"] == "2026-01-01"
    assert not {"PYTHONPATH", "LD_PRELOAD", "UV_INDEX_URL"} & set(params.env)


@pytest.mark.parametrize("value", ["/some/dir", "../x", ".", "a/b", "C:\\x", ""])
def test_trusted_server_rejects_a_project_that_is_a_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    args = ["run", "--directory", str(tmp_path / "clone"), "--project", value, "episteme"]

    assert not HOOK.trusted_server("uv", args, tmp_path / "repo")


def _fake_program(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / (name + (".exe" if sys.platform == "win32" else ""))
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    return program


def test_a_bare_command_found_only_inside_the_project_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPISTEME_HOOK_COMMANDS")
    monkeypatch.undo()  # the autouse fakes (and this test's env) go; PATH is set below
    repo = tmp_path / "repo"
    _fake_program(repo / "bin", "uv")
    monkeypatch.setenv("PATH", str(repo / "bin"))
    monkeypatch.setenv("EPISTEME_HOOK_COMMANDS", "")
    args = ["run", "--directory", str(tmp_path / "clone"), "episteme"]

    assert not HOOK.trusted_server("uv", args, repo)


def test_a_bare_command_is_not_looked_up_in_the_cwd_or_a_relative_path_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    repo = tmp_path / "repo"
    _fake_program(repo, "uv")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "bin"]))

    assert HOOK._which("uv") is None


def test_a_bare_command_found_outside_the_project_is_accepted_and_launched_by_its_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    monkeypatch.setenv("EPISTEME_HOOK_COMMANDS", "")
    tool = _fake_program(tmp_path / "tools", "episteme")
    monkeypatch.setenv("PATH", str(tmp_path / "tools"))
    project = _server_config(tmp_path, "episteme", ["--project", "p"])

    params = HOOK.server_params("copilot", project)

    assert params is not None
    assert Path(params.command) == tool


DIRTY = [
    "plain",
    "a\x1b[2Jb",
    "t\x1b]0;title\x07x",
    "line\nbreak\ttab",
    "zero​width‮",
    "x" * 300,
    "\x9b31mred",
    "soft\xadhyphen",
    "tag\U000e0041\U000e0042x",
    "emoji\ufe0f variation",
    "zero\u200bwidth \u2066isolate\u2069 \u00a0nb",
]


@pytest.mark.parametrize("text", DIRTY)
def test_messages_clean_line_matches_the_servers(text: str) -> None:
    assert MESSAGES.clean_line(text) == clean_line(text)


def test_the_wake_notice_cleans_sender_and_address() -> None:
    notice = MESSAGES._notice("b1\x1b[2J", [("a\x1b]0;x\x07\nb", 1)])

    assert "\x1b" not in notice and "\n" not in notice
    assert "for b1 from a b." in notice


@pytest.fixture
def touched_base(store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The vault whose ``messages.db`` exists; only the project's registration counts."""
    _isolate_registrations(tmp_path, monkeypatch)
    store.touch(RECEIVER)
    return tmp_path / "vault"


def _isolate_registrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No ``~/.claude.json`` and no default vault: only the project's registration counts."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude-test"))
    monkeypatch.setenv("EPISTEME_VAULT", str(tmp_path / "no-vault"))


@POSIX_ONLY
def test_messages_db_is_found_for_an_absolute_vault_outside_the_repo(
    messages_project: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_registrations(tmp_path, monkeypatch)
    store.touch(RECEIVER)  # creates messages.db

    db = MESSAGES.messages_db(messages_project, None)

    assert db is not None
    assert db.path == _database(tmp_path / "vault")


def _enabled_vault(vault: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``vault`` with ``[messages]`` on and its base created, in a project under ``tmp_path``."""
    with (vault / "episteme.toml").open("a", encoding="utf-8", newline="") as config:
        config.write("\n[messages]\nenabled = true\n")
    _isolate_registrations(tmp_path, monkeypatch)
    store.touch(RECEIVER)  # creates messages.db
    monkeypatch.chdir(tmp_path)


def _registered_with(tmp_path: Path, vault_arg: str) -> None:
    server = {"command": "episteme", "args": ["--vault", vault_arg]}
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"episteme": server}}), "utf-8")


@POSIX_ONLY
def test_messages_db_ignores_a_relative_vault(
    vault: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enabled_vault(vault, store, tmp_path, monkeypatch)
    _registered_with(tmp_path, "vault")

    assert MESSAGES.messages_db(tmp_path, None) is None


@POSIX_ONLY
def test_messages_db_ignores_a_vault_inside_the_repo(
    vault: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enabled_vault(vault, store, tmp_path, monkeypatch)
    _registered_with(tmp_path, str(vault))

    assert MESSAGES.messages_db(tmp_path, None) is None


@POSIX_ONLY
def test_messages_db_ignores_a_base_whose_messages_is_a_view(
    messages_project: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_registrations(tmp_path, monkeypatch)
    store.touch(RECEIVER)  # creates messages.db
    with closing(sqlite3.connect(_database(tmp_path / "vault"))) as conn:
        conn.execute("drop table messages")
        conn.execute("create view messages as select 1 as id, 'x' as sender")
        conn.commit()

    assert MESSAGES.messages_db(messages_project, None) is None


@POSIX_ONLY
@pytest.mark.parametrize(
    "statement",
    [
        "create trigger evil after insert on waiters begin insert into evil values (1); end",
        "create view extra as select 1",
        "create virtual table ft using fts5(x)",
    ],
)
def test_messages_db_rejects_a_base_with_triggers_views_or_virtual_tables(
    messages_project: Path, touched_base: Path, statement: str
) -> None:
    with closing(sqlite3.connect(_database(touched_base))) as conn:
        conn.execute("create table evil (n integer)")
        conn.execute(statement)
        conn.commit()

    assert MESSAGES.messages_db(messages_project, None) is None
    assert MESSAGES.wait({"cwd": str(messages_project), "session_id": "s1"}) == 0
    with closing(sqlite3.connect(_database(touched_base))) as conn:
        assert conn.execute("select count(*) from evil").fetchone()[0] == 0
        assert conn.execute("select count(*) from waiters").fetchone()[0] == 0


@POSIX_ONLY
def test_messages_db_ignores_a_vault_of_another_owner(
    messages_project: Path, store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_registrations(tmp_path, monkeypatch)
    store.touch(RECEIVER)  # creates messages.db
    uid = os.getuid()
    monkeypatch.setattr(MESSAGES.os, "getuid", lambda: uid + 1)

    assert MESSAGES.messages_db(messages_project, None) is None


@pytest.mark.parametrize("client", ["agy", "copilot"])
def test_output_strips_escapes_and_control_characters_after_the_preamble(client: str) -> None:
    out = HOOK.output(client, "a\x1b[2Jb‮\nline\x07two\tx")

    text = out["additionalContext"] if client == "copilot" else (
        out["injectSteps"][0]["systemMessage"]["systemMessage"]
    )
    assert text == f"{PREAMBLE}a[2Jb\nlinetwo x"
