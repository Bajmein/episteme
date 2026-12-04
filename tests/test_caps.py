"""Size caps (w.5d, w.5e): saved states, shown states and plans, search tags and loaded notes."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import mcp_client

from episteme.engine import READ_CAP, Engine
from episteme.errors import EpistemeError
from episteme.index import NOTE_MAX_BYTES
from episteme.session.store import SESSION_MAX

pytestmark = pytest.mark.anyio

LINE = "una línea del estado bastante larga para llenar\n"
PLAN_PATH = "/home/u/.claude/plans/plan-azul.md"


async def test_session_save_cuts_a_huge_body_at_a_line_break(vault: Path) -> None:
    body = "## Objetivo\n\n" + LINE * (SESSION_MAX // len(LINE) * 2)
    async with mcp_client(vault) as c:
        saved = await c.ok("session", action="save", title="Enorme", body=body)

    text = (vault / saved["path"]).read_text(encoding="utf-8")
    assert len(body) > SESSION_MAX
    assert "[episteme: state cut at 200,000 characters]" in text
    assert len(text) < SESSION_MAX + 1_000


async def test_session_show_cuts_the_content_to_the_read_cap(vault: Path) -> None:
    body = "## Objetivo\n\n" + LINE * 2_000
    async with mcp_client(vault) as c:
        await c.ok("session", action="save", title="Largo", body=body)
        shown = await c.ok("session", action="show")

    assert shown["truncated"] is True
    assert len(shown["content"]) <= READ_CAP


async def test_session_show_of_a_short_state_is_not_truncated(vault: Path) -> None:
    async with mcp_client(vault) as c:
        await c.ok("session", action="save", title="Corto", body="## Objetivo\n\nUno.\n")
        shown = await c.ok("session", action="show")

    assert shown["truncated"] is False


async def test_plan_show_cuts_the_content_to_the_read_cap(vault: Path) -> None:
    plan = "# Largo\n\n" + "una línea del plan bastante larga\n" * 2_000
    async with mcp_client(vault) as c:
        await c.ok("plan", action="save", plan=plan, plan_path=PLAN_PATH)
        shown = await c.ok("plan", action="show", slug="plan-azul")

    assert shown["truncated"] is True
    assert len(shown["content"]) <= READ_CAP


async def test_search_refuses_more_than_fifty_tags(vault: Path) -> None:
    async with mcp_client(vault) as c:
        error = await c.error("search", query="serena", tags=[f"t{i}" for i in range(51)])
        ok = await c.ok("search", query="serena", tags=[f"t{i}" for i in range(50)])

    assert error.startswith("invalid_argument:") and "50" in error
    assert ok["total"] == 0


def test_load_refuses_an_oversize_note_before_reading_it(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = vault / "memory" / "fabrik" / "enorme.md"
    big.write_bytes(b"# Enorme\n\n" + b"x" * NOTE_MAX_BYTES)
    eng = Engine(vault, "fabrik")
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("read the whole file"))

    with pytest.raises(EpistemeError, match="invalid_argument"):
        eng.load("memory/fabrik/enorme.md")
