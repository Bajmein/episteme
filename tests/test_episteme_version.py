"""The newer-release notice's version: PyPI first, git ls-remote when PyPI fails."""
# ruff: noqa: F811 (the imported fixtures are the arguments of the tests below)

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_episteme_hook import (  # noqa: F401  (fixtures: ``_no_network`` is autouse)
    DEFAULT_HINT,
    MESSAGES,
    NOTICE,
    SCRIPT,
    _no_network,
    _run,
    tags,
)


def _pypi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    (page := tmp_path / "pypi.json").write_text(body, encoding="utf-8")
    monkeypatch.setenv("EPISTEME_UPDATE_PYPI", page.as_uri())


def test_claude_notice_takes_the_version_from_pypi_without_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pypi(tmp_path, monkeypatch, '{"info": {"version": "9.1.0", "yanked": false}}')

    out = _run("claude", "SessionStart", {}, None)

    assert out["systemMessage"].startswith("\x1b[1;32mepisteme v9.1.0 disponible")


@pytest.mark.parametrize(
    "info", ['{"version": "9.1.0", "yanked": true}', '{"version": "9.1.0rc1", "yanked": false}']
)
def test_claude_skips_a_yanked_or_pre_release_pypi_version_without_asking_git(
    tags, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, info: str
) -> None:
    tags("v9.0.0")
    _pypi(tmp_path, monkeypatch, f'{{"info": {info}}}')

    assert _run("claude", "SessionStart", {}, None) == {}


def test_claude_falls_back_to_git_when_pypi_answers_broken_json(
    tags, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tags("v9.0.0")
    _pypi(tmp_path, monkeypatch, "{not json")

    out = _run("claude", "SessionStart", {}, None)

    assert out == {"systemMessage": f"\x1b[1;32m{NOTICE}\x1b[0m"}


def test_remote_version_falls_back_to_git_on_an_incomplete_http_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise http.client.IncompleteRead(b"")

    monkeypatch.setenv("EPISTEME_UPDATE_PYPI", "https://pypi.invalid/episteme.json")
    monkeypatch.setattr(MESSAGES.urllib.request, "urlopen", broken)
    monkeypatch.setattr(MESSAGES, "remote_tag", lambda: "v9.0.0")

    assert MESSAGES.remote_version() == "v9.0.0"


def test_claude_falls_back_to_git_when_the_pypi_url_is_not_https(
    tags, monkeypatch: pytest.MonkeyPatch
) -> None:
    tags("v9.0.0")
    monkeypatch.setenv("EPISTEME_UPDATE_PYPI", "http://pypi.invalid/episteme.json")

    out = _run("claude", "SessionStart", {}, None)

    assert out == {"systemMessage": f"\x1b[1;32m{NOTICE}\x1b[0m"}


def test_a_copy_without_the_update_script_gives_the_default_hint(tags, tmp_path: Path) -> None:
    tags("v9.0.0")
    copy = tmp_path / "copy" / "hooks"
    copy.mkdir(parents=True)
    manifest = SCRIPT.parents[1] / ".claude-plugin"
    shutil.copytree(manifest, copy.parent / ".claude-plugin")
    for name in (SCRIPT.name, "episteme-messages.py"):
        shutil.copy(SCRIPT.with_name(name), copy / name)

    args = ("--event", "SessionStart")
    result = subprocess.run(  # nosec B603: fixed interpreter and script
        [sys.executable, "-I", str(copy / SCRIPT.name), *("--client", "claude"), *args],
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["systemMessage"].endswith(f"{DEFAULT_HINT}\x1b[0m")
