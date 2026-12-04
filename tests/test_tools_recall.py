"""The recall tool through MCP: list, add and remove [recall] groups of episteme.toml."""

from __future__ import annotations

import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest
from conftest import mcp_client

pytestmark = pytest.mark.anyio

NOTE = "Other open sessions see this from their next session."


def _config(vault: Path) -> Path:
    return vault / "episteme.toml"


def _append(vault: Path, extra: str) -> None:
    path = _config(vault)
    path.write_text(path.read_text(encoding="utf-8") + "\n" + extra + "\n", encoding="utf-8")


def _recall_table(vault: Path) -> dict:
    return tomllib.loads(_config(vault).read_text(encoding="utf-8")).get("recall", {})


async def test_list_is_empty_without_recall_table(vault: Path) -> None:
    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="list")

    assert got == {"groups": [], "private": []}


async def test_list_shows_groups_and_sorted_private(vault: Path) -> None:
    _append(vault, '[recall]\ngroups = [["a", "b"]]\nprivate = ["z", "p"]')

    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="list")

    assert got == {"groups": [["a", "b"]], "private": ["p", "z"]}


async def test_add_creates_a_group_and_writes_it(vault: Path) -> None:
    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="add", projects=["a", "b", "a"])

    assert got == {"groups": [["a", "b"]], "private": [], "note": NOTE}
    assert _recall_table(vault) == {"groups": [["a", "b"]]}


async def test_add_to_an_existing_group(vault: Path) -> None:
    _append(vault, '[recall]\ngroups = [["a", "b"], ["c", "d"]]')

    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="add", projects=["e", "c"], group=1)

    assert got["groups"] == [["a", "b"], ["c", "d", "e"]]
    assert _recall_table(vault)["groups"] == [["a", "b"], ["c", "d", "e"]]


@pytest.mark.parametrize(
    ("arguments", "groups"),
    [
        ({"group": 0}, [["c", "d", "e"]]),
        ({"group": 1, "projects": ["e"]}, [["a", "b", "c"], ["c", "d"]]),
        ({"projects": ["c"]}, [["a", "b"], ["d", "e"]]),
        ({"group": 1, "projects": ["c", "d"]}, [["a", "b", "c"]]),
    ],
)
async def test_remove(vault: Path, arguments: dict, groups: list) -> None:
    _append(vault, '[recall]\ngroups = [["a", "b", "c"], ["c", "d", "e"]]')

    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="remove", **arguments)

    assert got["groups"] == groups
    assert _recall_table(vault)["groups"] == groups


async def test_remove_last_group_drops_the_key_and_keeps_the_table(vault: Path) -> None:
    _append(vault, '[recall]\ngroups = [["a", "b"]]\nignore = ["user"]')

    async with mcp_client(vault) as c:
        got = await c.ok("recall", action="remove", projects=["a"])

    assert got["groups"] == []
    assert _recall_table(vault) == {"ignore": ["user"]}


async def test_add_keeps_comments_and_the_rest_of_the_file(vault: Path) -> None:
    _append(vault, "[recall]\n# grupos de recall\nignore = [\"user\"]  # ruido\n")
    before = _config(vault).read_text(encoding="utf-8")

    async with mcp_client(vault) as c:
        await c.ok("recall", action="add", projects=["a", "b"])

    after = _config(vault).read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\n"))
    assert "# grupos de recall" in after and "# ruido" in after
    assert "# escritura solo vía remember/revise" in after


@pytest.mark.parametrize(
    ("arguments", "needle"),
    [
        ({"action": "add", "projects": ["a", "perfiles"]}, '"perfiles" is private'),
        ({"action": "add", "projects": ["a", "_shared"]}, '"_shared" is always included'),
        ({"action": "add", "projects": ["a", ""]}, "empty"),
        ({"action": "add", "projects": ["a", "../x"]}, '"../x" is not a project name'),
        ({"action": "add", "projects": ["a", "CON"]}, '"CON" is not a project name'),
        ({"action": "add", "projects": ["a", "b c"]}, '"b c" is not a project name'),
        ({"action": "add", "projects": ["a"]}, "at least 2 projects"),
        ({"action": "add", "projects": ["c"], "group": 3}, "group 3 does not exist"),
        ({"action": "remove", "group": -1}, "group -1 does not exist"),
        ({"action": "remove"}, "needs group or projects"),
        ({"action": "add"}, "needs projects"),
        ({"action": "move"}, 'unknown action "move"'),
        ({"action": "list", "group": 0}, 'group does not apply to action="list"'),
    ],
)
async def test_bad_calls_are_refused_without_writing(
    vault: Path, arguments: dict, needle: str
) -> None:
    _append(vault, '[recall]\ngroups = [["a", "b"]]\nprivate = ["perfiles"]')
    before = _config(vault).read_text(encoding="utf-8")

    async with mcp_client(vault) as c:
        text = await c.error("recall", **arguments)

    assert text.startswith("invalid_argument:")
    assert needle in text
    assert _config(vault).read_text(encoding="utf-8") == before


async def test_added_group_reaches_the_recall_of_the_same_session(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        await c.ok("context", mode="welcome", session="g", prompt="hola")
        made = await c.ok(
            "remember",
            type="decision",
            title="Zorbflux dicta el formato",
            body="Sin más.",
            project="hermano",
        )
        before = await c.ok("context", mode="welcome", session="g", prompt="zorbflux")
        await c.ok("recall", action="add", projects=["fabrik", "hermano"])
        after = await c.ok("context", mode="welcome", session="g", prompt="zorbflux formato")

    assert made["path"] not in before["text"]
    assert made["path"] in after["text"] and " · hermano" in after["text"]


async def test_two_open_sessions_keep_each_others_groups(vault: Path) -> None:
    async with mcp_client(vault) as first, mcp_client(vault) as second:
        await first.ok("recall", action="add", projects=["a", "b"])
        got = await second.ok("recall", action="add", projects=["c", "d"])

    assert got["groups"] == [["a", "b"], ["c", "d"]]
    assert _recall_table(vault) == {"groups": [["a", "b"], ["c", "d"]]}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
async def test_write_keeps_the_file_mode(vault: Path) -> None:
    os.chmod(_config(vault), 0o700)

    async with mcp_client(vault) as c:
        await c.ok("recall", action="add", projects=["a", "b"])

    assert stat.S_IMODE(os.stat(_config(vault)).st_mode) == 0o700
