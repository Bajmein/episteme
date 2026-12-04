"""The transcripts the extraction order accepts: only those under a Claude ``projects`` folder."""

from __future__ import annotations

import ntpath
import os
import sys
import tempfile
from pathlib import Path

import pytest
from conftest import mcp_client

from episteme.engine import Engine
from episteme.session import store
from episteme.session.actions import extraction_order
from episteme.session.capture import valid_transcript

pytestmark = pytest.mark.anyio

CONFIG = os.path.join(tempfile.gettempdir(), "episteme-transcript-root-config")
PROJECTS = os.path.join(CONFIG, "projects")
GOOD = os.path.join(PROJECTS, "-home-u-repo", "abc.jsonl")
SUMMARY = (
    "<estado-sesion>\n# Hilo\n\n## Objetivo\n\nProbar.\n\n## Siguiente paso\n\nSeguir.\n"
    "</estado-sesion>"
)


async def _capture(c, transcript: str) -> None:
    await c.ok(
        "session",
        action="capture",
        summary=SUMMARY,
        session="abc-1",
        transcript=transcript,
        hook_event="PostCompact",
    )


@pytest.fixture(autouse=True)
def _claude_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", CONFIG)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(store, "LAST_TRANSCRIPT", [])


@pytest.mark.parametrize(
    "transcript",
    [
        GOOD,
        os.path.join(PROJECTS, "-home-u-repo", "a b.jsonl"),
        os.path.join(PROJECTS, "-home-u-repo", "sub", "a.jsonl"),
    ],
)
def test_a_transcript_under_the_config_root_is_valid(transcript: str) -> None:
    assert valid_transcript(transcript) == transcript


@pytest.mark.parametrize(
    "transcript",
    [
        os.path.join(tempfile.gettempdir(), "outside", "abc.jsonl"),
        PROJECTS + "/-home-u-repo/../../abc.jsonl",
        os.path.join(PROJECTS, "-home-u-repo", "-abc.jsonl"),
        os.path.join(PROJECTS, "-home-u-repo", "-sub", "abc.jsonl"),
        os.path.join(PROJECTS, "abc.jsonl"),
        os.path.join(CONFIG, "abc.jsonl"),
        os.path.join("projects", "-home-u-repo", "abc.jsonl"),
        GOOD.replace(".jsonl", ".txt"),
        None,
        "",
    ],
)
def test_a_transcript_outside_the_root_is_refused(transcript: str | None) -> None:
    assert valid_transcript(transcript) is None


def test_any_claude_folder_of_the_home_is_a_root(tmp_path: Path) -> None:
    home = tmp_path / "home"
    path = home / ".claude-gmail" / "projects" / "-home-u-repo" / "abc.jsonl"
    other = home / ".config" / "projects" / "-home-u-repo" / "abc.jsonl"
    path.parent.mkdir(parents=True)

    assert valid_transcript(str(path)) == str(path)
    assert valid_transcript(str(other)) is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_link_that_leaves_the_root_is_refused(tmp_path: Path, monkeypatch) -> None:
    config = tmp_path / "cfg"
    (config / "projects").mkdir(parents=True)
    (config / "projects" / "-repo").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))

    assert valid_transcript(str(config / "projects" / "-repo" / "abc.jsonl")) is None


def test_a_windows_path_with_a_space_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    config = "C:\\Users\\Ana Pérez\\.claude"
    monkeypatch.setattr(os, "path", ntpath)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", config)
    path = config + "\\projects\\C--Users-Ana\\a.jsonl"

    assert valid_transcript(path) == path
    assert valid_transcript("C:\\Users\\Ana Pérez\\other\\projects\\x\\a.jsonl") is None
    assert valid_transcript(config + "\\projects\\x\\..\\..\\a.jsonl") is None


async def test_compact_outside_the_root_gets_no_extraction_order(vault: Path) -> None:
    outside = os.path.join(tempfile.gettempdir(), "outside", "abc.jsonl")
    async with mcp_client(vault) as c:
        res = await c.ok("session", action="restore", source="compact", transcript=outside)
        ok = await c.ok("session", action="restore", source="compact", transcript=GOOD)

    assert "extract" not in res
    assert ok["extract"].endswith(f"transcript={GOOD}")


async def test_clear_outside_the_root_gets_no_extraction_order(vault: Path) -> None:
    outside = os.path.join(tempfile.gettempdir(), "outside", "abc.jsonl")
    async with mcp_client(vault) as c:
        await c.ok("session", action="end", transcript=outside, reason="clear")
        res = await c.ok("session", action="restore", source="clear")

    assert "extract" not in res


async def test_a_state_transcript_outside_the_root_gets_no_extraction_order(vault: Path) -> None:
    outside = os.path.join(tempfile.gettempdir(), "outside", "abc.jsonl")
    async with mcp_client(vault) as c:
        await _capture(c, outside)
    async with mcp_client(vault) as c:
        res = await c.ok("session", action="restore", session="abc-2")

    assert res["found"] is True and "extract" not in res


async def test_a_state_transcript_under_the_root_still_gets_the_order(vault: Path) -> None:
    async with mcp_client(vault) as c:
        await _capture(c, GOOD)
    async with mcp_client(vault) as c:
        res = await c.ok("session", action="restore", session="abc-2")

    assert res["extract"].endswith(f"transcript={GOOD}")


def test_the_state_of_another_project_is_not_named_in_the_order(vault: Path) -> None:
    engine = Engine(vault, "fabrik")
    state = {"source": "session", "path": "sesiones/otro/h.md", "saved_at": "2026-12-01T10:00:00"}

    order = extraction_order(engine, "fabrik", GOOD, state)

    assert "estado=nuevo" in order and "desde=inicio" in order
