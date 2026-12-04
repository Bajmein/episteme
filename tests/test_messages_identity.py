"""Messages: the ids cap, the send limit, the sender's project and the write-once session id."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_tools_messages import AGY_META, _enable, peer

from episteme.messages import MAX_SENDS
from episteme.tools.messages import IDS_MAX

pytestmark = pytest.mark.anyio


async def test_done_refuses_more_than_the_ids_cap(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b:
        await b.hook("UserPromptSubmit", prompt="hi")
        error = await b.error("messages", action="done", ids=list(range(1, IDS_MAX + 2)))
        ok = await b.ok("messages", action="done", ids=list(range(1, IDS_MAX + 1)))

    assert error.startswith("invalid_argument:") and str(IDS_MAX) in error
    assert ok == {"done": []}


async def _exhaust(b, a, target: str) -> None:  # type: ignore[no-untyped-def]
    for _ in range(MAX_SENDS):
        await b.ok("messages", action="send", to=target, body="ping")
    refused = await b.error("messages", action="send", to=target, body="one more")
    assert refused.startswith("invalid_argument:")


async def test_a_human_prompt_resets_the_send_budget(vault: Path) -> None:
    # límite aceptado (decisión de kenno, 04-12-2026): un hook UserPromptSubmit con prompt
    # reinicia el cupo; el modelo puede dispararlo, pero no suplantar otra sesión (ver abajo).
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        await a.ok("messages", action="who")
        target = (await b.ok("messages", action="who"))["sessions"][0]["address"]
        await _exhaust(b, a, target)

        await b.hook("UserPromptSubmit", prompt="hi")
        sent = await b.ok("messages", action="send", to=target, body="after the reset")

    assert sent["recipients"] == [target]


async def test_a_hook_with_another_session_id_does_not_reset_the_budget(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        await a.ok("messages", action="who")
        target = (await b.ok("messages", action="who"))["sessions"][0]["address"]
        await _exhaust(b, a, target)

        await b.hook("UserPromptSubmit", prompt="hi", session="someone-else")
        error = await b.error("messages", action="send", to=target, body="still refused")

    assert error.startswith("invalid_argument:")


async def test_the_session_id_changes_only_on_session_start_clear_or_resume(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b:
        await b.hook("UserPromptSubmit", prompt="hi", session="sess-a")
        first = (await b.ok("messages", action="who"))["you"]
        await b.hook("UserPromptSubmit", prompt="hi", session="sess-b")
        await b.hook("SessionStart", session="sess-c", source="startup")
        same = (await b.ok("messages", action="who"))["you"]
        await b.hook("SessionStart", session="sess-d", source="clear")
        cleared = (await b.ok("messages", action="who"))["you"]
        await b.hook("UserPromptSubmit", prompt="hi", session="sess-e")
        still = (await b.ok("messages", action="who"))["you"]
        await b.hook("SessionStart", session="sess-f", source="resume")
        resumed = (await b.ok("messages", action="who"))["you"]

    assert same == first
    assert cleared != first
    assert still == cleared
    assert resumed not in (first, cleared)


async def test_send_from_a_project_outside_the_configured_ones_is_refused(vault: Path) -> None:
    _enable(vault, 'projects = ["otro"]')
    async with peer(vault, "claude-code") as b:
        await b.hook("UserPromptSubmit", prompt="hi")
        error = await b.error("messages", action="send", to="claude-proton.otro.ffff", body="x")

    assert error.startswith("invalid_argument:")
    assert "projects" in error
