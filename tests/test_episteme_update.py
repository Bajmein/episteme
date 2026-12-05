"""plugin/hooks/episteme-update.py: server, plugins and projects up to the latest version."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[1] / "plugin" / "hooks" / "episteme-update.py"


def _module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPDATE = _module(SCRIPT, "episteme_update")
PLUGIN_VERSION = UPDATE._sync().version()
ALL = frozenset({"uv", "pgrep", "claude"})
TOOL_DIR = "/home/someone/.local/share/uv/tools"


class Fake:
    """Stands in for ``_command``: records calls and answers uv and pgrep."""

    def __init__(self, tools: str = "episteme-memory v0.1.0\n", pids: str = "") -> None:
        self.calls: list[tuple[str, ...]] = []
        self.answers = {("tool", "list"): tools, ("tool", "dir"): TOOL_DIR + "\n"}
        self.pids = pids
        self.pgrep_code: int | None = None

    def __call__(self, *args: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        out = self.answers.get(args[1:3], "")
        if args[0] == "/bin/pgrep":
            out = self.pids
        code = 1 if args[0] == "/bin/pgrep" and not out else 0
        if args[0] == "/bin/pgrep" and self.pgrep_code is not None:
            code = self.pgrep_code
        return subprocess.CompletedProcess(list(args), code, out, "")

    def ran(self, *words: str) -> bool:
        return any(call[1 : 1 + len(words)] == words for call in self.calls)


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch):
    messages = UPDATE.sibling("episteme-messages.py", "episteme_messages")
    monkeypatch.setattr(messages, "remote_version", lambda: "v9.9.9")
    monkeypatch.setattr(UPDATE.sys, "platform", "linux")

    def make(fake: Fake, on_path: frozenset[str] | set[str] = ALL) -> Fake:
        monkeypatch.setattr(UPDATE, "_command", fake)
        monkeypatch.setattr(UPDATE.shutil, "which", lambda n: f"/bin/{n}" if n in on_path else None)
        return fake

    return make


def test_installs_the_latest_with_double_equals(setup, capsys) -> None:
    fake = setup(Fake())

    UPDATE.run([], check=False)

    assert ("/bin/uv", "tool", "install", "episteme-memory==9.9.9") in fake.calls
    assert not fake.ran("tool", "uninstall")
    assert "v0.1.0 → v9.9.9" in capsys.readouterr().out


def test_the_old_git_tool_goes_first(setup) -> None:
    fake = setup(Fake(tools="episteme v0.39.0\nepisteme-memory v0.1.0\n"))

    UPDATE.run([], check=False)

    assert fake.calls.index(("/bin/uv", "tool", "uninstall", "episteme")) < fake.calls.index(
        ("/bin/uv", "tool", "install", "episteme-memory==9.9.9")
    )


def test_running_servers_keep_the_server(setup, capsys) -> None:
    fake = setup(Fake(pids="123\n456\n"))

    UPDATE.run([], check=False)

    assert not fake.ran("tool", "install")
    [pgrep] = [c for c in fake.calls if c[0] == "/bin/pgrep"]
    assert pgrep[2].startswith("^" + TOOL_DIR.replace(".", r"\."))
    out = capsys.readouterr().out
    assert "pid 123, 456" in out
    assert "hay servidores corriendo" in out


def test_without_claude_there_are_no_plugin_steps(setup, capsys) -> None:
    fake = setup(Fake(), on_path={"uv", "pgrep"})

    UPDATE.run([], check=False)

    assert not any(c[0] == "/bin/claude" for c in fake.calls)
    if PLUGIN_VERSION != "9.9.9":
        assert "claude plugin update episteme@episteme" in capsys.readouterr().out


def test_claude_updates_the_marketplace_and_both_plugins(setup, capsys) -> None:
    fake = setup(Fake())

    UPDATE.run([], check=False)

    assert [c[1:] for c in fake.calls if c[0] == "/bin/claude"] == [
        ("plugin", "marketplace", "update", "episteme"),
        ("plugin", "update", "episteme@episteme"),
        ("plugin", "update", "episteme-docs@episteme"),
    ]
    assert "/reload-plugins" in capsys.readouterr().out


def test_the_last_line_names_the_three_versions(setup, capsys) -> None:
    setup(Fake(pids="7\n"))

    UPDATE.run([], check=False)

    out = capsys.readouterr().out
    assert f"episteme: servidor v0.1.0, plugin v{PLUGIN_VERSION}, última v9.9.9" in out
    assert "el servidor no está en la última: servidores corriendo" in out


def test_check_changes_nothing(setup, tmp_path: Path) -> None:
    fake = setup(Fake())

    UPDATE.run([tmp_path], check=True)

    assert not fake.ran("tool", "install")
    assert not any(c[0] == "/bin/claude" for c in fake.calls)
    [sync] = [c for c in fake.calls if c[0] == UPDATE.sys.executable]
    assert sync[-1] == "--check"
    assert "--global" in sync
    assert str(tmp_path.resolve()) in sync


def test_an_old_uvx_registration_is_reported_not_written(setup, tmp_path: Path, capsys) -> None:
    setup(Fake())
    project = tmp_path / "proj"
    (project / ".claude").mkdir(parents=True)
    (project / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    mcp = project / ".mcp.json"
    text = json.dumps(
        {"mcpServers": {"episteme": {"command": "uvx", "args": ["episteme-memory==0.2.0"]}}}
    )
    mcp.write_text(text, encoding="utf-8")

    UPDATE.run([tmp_path], check=False)

    assert "episteme-memory==0.2.0 (última 9.9.9)" in capsys.readouterr().out
    assert mcp.read_text(encoding="utf-8") == text


def test_without_uv_nothing_is_installed(setup, capsys) -> None:
    fake = setup(Fake(), on_path={"claude"})

    UPDATE.run([], check=False)

    assert not any(c[0] == "/bin/uv" for c in fake.calls)
    out = capsys.readouterr().out
    assert "uv no está en PATH" in out
    assert "el servidor no está en la última: sin uv" in out


def test_without_a_latest_version_nothing_runs(setup, monkeypatch, capsys) -> None:
    fake = setup(Fake())
    monkeypatch.setattr(UPDATE.sibling("episteme-messages.py", "episteme_messages"),
                        "remote_version", lambda: None)

    UPDATE.run([], check=False)

    assert fake.calls == []
    assert "no se instala nada" in capsys.readouterr().out


def _pgrep_fails(fake: Fake) -> None:
    fake.pgrep_code = 2


def _no_tool_dir(fake: Fake) -> None:
    fake.answers[("tool", "dir")] = ""


@pytest.mark.parametrize("break_guard", [_pgrep_fails, _no_tool_dir], ids=["rc2", "no-dir"])
def test_an_unknown_guard_keeps_the_server(setup, capsys, break_guard) -> None:
    fake = Fake()
    break_guard(fake)
    setup(fake)

    UPDATE.run([], check=False)

    assert not fake.ran("tool", "install")
    assert "no pude comprobar si hay servidores corriendo" in capsys.readouterr().out


def test_without_pgrep_the_server_is_kept(setup, capsys) -> None:
    fake = setup(Fake(), on_path={"uv", "claude"})

    UPDATE.run([], check=False)

    assert not fake.ran("tool", "install")
    assert "no pude comprobar si hay servidores corriendo" in capsys.readouterr().out


def test_an_unexpected_error_still_exits_0(setup, monkeypatch, capsys) -> None:
    setup(Fake())

    def boom() -> str:
        raise RuntimeError("roto")

    messages = UPDATE.sibling("episteme-messages.py", "episteme_messages")
    monkeypatch.setattr(messages, "remote_version", boom)
    monkeypatch.setattr(UPDATE.sys, "argv", ["episteme-update.py"])

    assert UPDATE.main() == 0
    assert "episteme-update: falló (RuntimeError: roto)" in capsys.readouterr().out
