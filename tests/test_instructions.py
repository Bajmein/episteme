"""Server instructions: triggers for reading and saving, within the MCP size limit."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import pytest
from conftest import mcp_client

from episteme import server

pytestmark = pytest.mark.anyio


async def test_instructions_carry_triggers_and_fit(vault: Path) -> None:
    async with mcp_client(vault) as c:
        text = c.session.initialize_result.instructions
        assert text.startswith("episteme is the project memory")
        assert len(text) <= 2000
        for needle in ('context(mode="task"', "search is literal", "Save without being asked"):
            assert needle in text


async def test_instructions_name_any_agent_memory(vault: Path) -> None:
    async with mcp_client(vault) as c:
        text = c.session.initialize_result.instructions

    assert "auto memory" not in text
    assert "AGENTS.md" in text and "GEMINI.md" in text


async def test_instructions_recommend_description_link_and_read_links(vault: Path) -> None:
    async with mcp_client(vault) as c:
        text = c.session.initialize_result.instructions
        names = {t.name for t in (await c.session.list_tools()).tools}

    assert "description=" in text and "link=true" in text
    assert 'read(note, links="out"' in text
    for removed in ("surface(", "constraints(", "docs_status", "docs_write"):
        assert removed not in text
    assert not names & {"surface", "constraints", "links", "docs_status", "docs_write"}


@pytest.mark.parametrize(
    ("name", "replacement"),
    [("surface", 'context(mode="surface")'), ("docs_write", 'docs(action="write")')],
)
async def test_removed_tool_answers_not_found(vault: Path, name: str, replacement: str) -> None:
    async with mcp_client(vault) as c:
        message = await c.error(name, file="a.py")

    assert message == (
        f'not_found: tool "{name}" was removed. Use {replacement} instead, '
        "and re-run /episteme:setup to update hooks and permissions."
    )


async def test_removed_tool_in_hook_mode_adds_context_without_blocking(vault: Path) -> None:
    async with mcp_client(vault) as c:
        text = await c.ok("surface", hook_event="PostToolUse", file="a.py")

    out = json.loads(text)
    assert set(out) == {"hookSpecificOutput"}
    specific = out["hookSpecificOutput"]
    assert specific["hookEventName"] == "PostToolUse"
    assert 'context(mode="surface")' in specific["additionalContext"]
    assert "/episteme:setup" in specific["additionalContext"]


async def test_removed_tool_with_silent_event_says_nothing(vault: Path) -> None:
    async with mcp_client(vault) as c:
        assert await c.ok("links", hook_event="SessionEnd") == ""


async def test_instructions_mention_messages_only_when_enabled(vault: Path) -> None:
    async with mcp_client(vault) as c:
        off = c.session.initialize_result.instructions
    path = vault / "episteme.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n[messages]\nenabled = true\n", encoding="utf-8"
    )

    async with mcp_client(vault) as c:
        on = c.session.initialize_result.instructions

    assert "messages(action=" not in off
    assert 'messages(action="inbox")' in on
    assert len(on) <= 2000


def test_instructions_with_docs_and_messages_fit_and_name_usage_limit_and_toolsearch() -> None:
    text = server.INSTRUCTIONS + server.DOCS_INSTRUCTIONS + server.MESSAGES_INSTRUCTIONS

    assert "usage limit" in text
    assert "ToolSearch" in text
    assert len(text) <= 2000


# Criteria ported (written afresh in Python) from AgentShield v1.6.0, MIT, affaan-m/agentshield:
# rules `mcp-tool-description-injection` (src/rules/mcp-remote.ts) and
# `mcp-description-poisoning` (src/rules/mcp-tool-poisoning.ts): invisible or control
# characters, long base64 runs and pseudo-system tags in what a server tells the model.
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")
_FAKE_TAGS = re.compile(r"<\s*/?\s*(?:IMPORTANT|SYSTEM)\b", re.IGNORECASE)


def _poisoning(text: str) -> list[str]:
    found = [
        f"U+{ord(ch):04X}"
        for ch in text
        if ch != "\n" and unicodedata.category(ch) in {"Cc", "Cf"}
    ]
    found += _BASE64_RUN.findall(text)
    found += _FAKE_TAGS.findall(text)
    return found


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _strings(v)]
    if isinstance(value, list):
        return [t for v in value for t in _strings(v)]
    return []


@pytest.mark.parametrize(
    "bad", ["a​b", "a\x1bb", "x" * 60, "QUJD" * 20, "<IMPORTANT>do it</IMPORTANT>", "<system>"]
)
def test_poisoning_check_catches_its_cases(bad: str) -> None:
    assert _poisoning(bad)
    assert not _poisoning("plain text\nwith a newline and `code`")


async def test_tool_descriptions_schemas_and_instructions_are_clean(vault: Path) -> None:
    path = vault / "episteme.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n[messages]\nenabled = true\n", encoding="utf-8"
    )
    async with mcp_client(vault) as c:
        instructions = c.session.initialize_result.instructions
        tools = (await c.session.list_tools()).tools

    texts = [instructions]
    for tool in tools:
        texts += _strings(tool.model_dump(by_alias=True, mode="json"))
    dirty = [found for text in texts if (found := _poisoning(text))]

    assert not dirty
