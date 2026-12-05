"""The messages tool and context(mode="messages") through MCP, with two clients on one vault."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import TODAY, Client

pytestmark = pytest.mark.anyio

AGY_META = {"antigravity.google/root_conversation_id": "conv-agy"}
CLAUDE_SESSION = "claude-session-1"


def _enable(vault: Path, extra: str = "") -> None:
    path = vault / "episteme.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + f"\n[messages]\nenabled = true\n{extra}\n", encoding="utf-8")


class Peer(Client):
    """A client with a name and optional ``_meta`` on every call."""

    meta: dict[str, Any] | None = None

    async def call(self, name: str, **arguments: Any) -> tuple[bool, str]:
        result = await self.session.call_tool(name, arguments, meta=self.meta)
        return bool(result.is_error), "".join(getattr(b, "text", "") for b in result.content)

    async def hook(self, event: str, **arguments: Any) -> str:
        arguments.setdefault("session", CLAUDE_SESSION)
        is_error, text = await self.call(
            "context", mode="messages", hook_event=event, **arguments
        )
        assert not is_error, text
        return text


@asynccontextmanager
async def peer(
    vault: Path,
    name: str,
    meta: dict[str, Any] | None = None,
    env: dict[str, str] | None = None,
) -> AsyncGenerator[Peer]:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from mcp.types import Implementation

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "episteme", "--vault", str(vault), "--project", "fabrik"],
        env={
            "EPISTEME_TODAY": TODAY,
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            "CLAUDE_CONFIG_DIR": "/home/someone/.claude-proton",
            **{k: v for k, v in os.environ.items() if k.startswith("COVERAGE_")},
            **(env or {}),
        },
    )
    with open(os.devnull, "w") as errlog:
        async with (
            stdio_client(params, errlog=errlog) as (read, write),
            ClientSession(read, write, client_info=Implementation(name=name, version="0")) as s,
        ):
            await s.initialize()
            client = Peer(s)
            client.meta = meta
            yield client


async def test_tool_is_absent_when_messages_are_disabled(vault: Path) -> None:
    async with peer(vault, "agy-test", AGY_META) as a:
        names = {t.name for t in (await a.session.list_tools()).tools}

    assert "messages" not in names


async def test_hook_mode_is_silent_when_messages_are_disabled(vault: Path) -> None:
    async with peer(vault, "claude-code") as b:
        text = await b.hook("UserPromptSubmit", prompt="hello")

    assert text == ""
    assert not (vault / ".index" / "messages.db").exists()


async def test_urgent_message_travels_from_agy_to_claude_and_back(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hello there")
        sessions = (await a.ok("messages", action="who"))["sessions"]
        target = sessions[0]["address"]
        sent = await a.ok("messages", action="send", to=target, body="please stop", urgent=True)

        notice = json.loads(await b.hook("PostToolBatch"))
        again = await b.hook("PostToolBatch")
        inbox = (await b.ok("messages", action="inbox"))["messages"]
        reply = await b.ok("messages", action="send", reply_to=inbox[0]["id"], body="done it")
        a_sent = (await a.ok("messages", action="sent"))["messages"]
        b_sent = (await b.ok("messages", action="sent"))["messages"]
        inbox_a = (await a.ok("messages", action="inbox"))["messages"]

    assert target.startswith("claude-proton.fabrik.")
    assert sent["recipients"] == [target]
    context = notice["hookSpecificOutput"]
    assert context["hookEventName"] == "PostToolBatch"
    assert "1 new (1 urgent)" in context["additionalContext"]
    assert "please stop" not in context["additionalContext"]
    assert "(urgent)" in notice["systemMessage"]
    assert again == ""
    assert [m["body"] for m in inbox] == ["please stop"]
    assert reply["recipients"][0].startswith("agy.fabrik.")
    assert a_sent[0]["deliveries"][0]["state"] == "done"
    assert b_sent[0]["deliveries"][0]["state"] == "pending"
    assert [m["body"] for m in inbox_a] == ["done it"]


async def test_who_returns_a_full_address_others_can_send_to(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        you = (await b.ok("messages", action="who"))["you"]
        await a.ok("messages", action="send", to=you, body="to your address")
        inbox = (await b.ok("messages", action="inbox"))["messages"]

    assert you.startswith("claude-proton.fabrik.")
    assert [m["body"] for m in inbox] == ["to your address"]


async def test_send_warns_when_the_recipient_is_idle(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        you = (await b.ok("messages", action="who"))["you"]
        with closing(sqlite3.connect(vault / ".index" / "messages.db")) as conn, conn:
            conn.execute(
                "update sessions set last_seen = ? where address = ?",
                ((datetime.now(UTC) - timedelta(hours=1)).isoformat(), you),
            )
        sent = await a.ok("messages", action="send", to=you, body="still there?")
        listed = (await a.ok("messages", action="who"))["sessions"]

    assert sent["recipients"] == [you]
    assert [(w["to"], w["alternatives"]) for w in sent["warnings"]] == [(you, [])]
    assert sent["warnings"][0]["idle_minutes"] >= 30
    assert "idle_minutes" in listed[0]


async def test_who_and_send_mark_a_session_that_left(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        you = (await b.ok("messages", action="who"))["you"]
        with closing(sqlite3.connect(vault / ".index" / "messages.db")) as conn, conn:
            conn.execute(
                "update sessions set left_at = ? where address = ?",
                (datetime.now(UTC).isoformat(), you),
            )
        listed = (await a.ok("messages", action="who"))["sessions"]
        sent = await a.ok("messages", action="send", to=you, body="still there?")

    assert [(s["address"], s.get("left")) for s in listed] == [(you, True)]
    assert sent["recipients"] == [you]
    [warning] = sent["warnings"]
    assert warning["left"] is True and warning["idle_minutes"] < 30


async def test_reply_marks_the_original_done(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        await a.ok("messages", action="send", to=target, body="question")
        original = (await b.ok("messages", action="inbox"))["messages"][0]["id"]
        await b.ok("messages", action="send", reply_to=original, body="answer")
        sent = (await a.ok("messages", action="sent"))["messages"]
        mine = (await b.ok("messages", action="inbox"))["messages"]

    assert sent[0]["deliveries"][0]["state"] == "done"
    assert mine == []


async def test_claude_without_session_cannot_send(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b:
        err = await b.error("messages", action="who")

    assert err.startswith("invalid_argument:")
    assert "not identified yet" in err


async def test_copilot_without_session_id_cannot_send(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "copilot-cli") as c:
        err = await c.error("messages", action="who")

    assert err.startswith("invalid_argument:")
    assert "does not identify its session" in err


async def test_unknown_address_is_not_found(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "agy-test", AGY_META) as a:
        err = await a.error("messages", action="send", to="agy.fabrik.ffff", body="x")

    assert err.startswith("not_found:")


async def test_arguments_that_do_not_apply_are_refused(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "agy-test", AGY_META) as a:
        stray = await a.error("messages", action="inbox", body="x")
        unknown = await a.error("messages", action="shout")

    assert "body does not apply" in stray
    assert unknown.startswith("invalid_argument:")


async def test_isolated_client_is_not_reachable(vault: Path) -> None:
    _enable(vault, 'isolated = ["claude-proton"]')
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        who = (await a.ok("messages", action="who"))["sessions"]

    assert who == []


async def test_subagent_calls_and_bad_sessions_are_ignored(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b:
        sub = await b.hook("PostToolBatch", agent_id="agent-7")
        placeholder = await b.hook("PostToolBatch", agent_id="${agent_id}")
        odd = await b.hook("PostToolBatch", session="bad|id")

    assert (sub, placeholder, odd) == ("", "", "")


async def test_stop_reminds_an_open_urgent_message_twice(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        sent = await a.ok("messages", action="send", to=target, body="now", urgent=True)
        first = json.loads(await b.hook("Stop"))
        second = json.loads(await b.hook("Stop"))
        third = json.loads(await b.hook("Stop"))
        fourth = await b.hook("Stop")

    assert first["hookSpecificOutput"]["hookEventName"] == "Stop"
    assert "1 new (1 urgent)" in first["hookSpecificOutput"]["additionalContext"]
    assert "flagged by the sender" in first["hookSpecificOutput"]["additionalContext"]
    reminder = second["hookSpecificOutput"]["additionalContext"]
    assert "still open" in reminder
    assert f"[{sent['id']}] from " in reminder and "\nnow\n" in reminder
    assert "lo marcó el remitente" in reminder
    assert "still open" in third["hookSpecificOutput"]["additionalContext"]
    assert fourth == ""


async def test_human_prompt_resets_the_send_budget(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        for _ in range(10):
            await a.ok("messages", action="send", to=target, body="spam")
        spent = await a.error("messages", action="send", to=target, body="spam")
        await a.hook("UserPromptSubmit", prompt="a human typed this", session="conv-agy")
        later = await a.ok("messages", action="send", to=target, body="again")

    assert "budget" in spent
    assert later["recipients"] == [target]


async def test_copilot_block_reason_sent_back_as_a_prompt_keeps_the_budget(vault: Path) -> None:
    _enable(vault)
    async with (
        peer(vault, "agy-test", AGY_META) as a,
        peer(vault, "copilot-cli", env=COPILOT_ENV) as c,
    ):
        await a.ok("messages", action="who")
        target = (await c.ok("messages", action="who"))["sessions"][0]["address"]
        for _ in range(10):
            await c.ok("messages", action="send", to=target, body="spam")
        mine = next(
            s["address"]
            for s in (await a.ok("messages", action="who"))["sessions"]
            if s["address"].startswith("copilot.")
        )
        await a.ok("messages", action="send", to=mine, body="x")
        bodies = json.loads(await c.hook("PostToolBatch", session="cop-1"))
        reason = bodies["hookSpecificOutput"]["additionalContext"]
        await c.hook("UserPromptSubmit", prompt=reason, session="cop-1")
        spent = await c.error("messages", action="send", to=target, body="spam")

    assert reason.startswith("episteme · messages:")
    assert "budget" in spent


async def test_copilot_hook_gets_the_full_body(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "agy-test", AGY_META) as a, peer(vault, "copilot-cli") as c:
        await c.hook("UserPromptSubmit", prompt="hi", session="cop-1")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        await a.ok("messages", action="send", to=target, body="secret-free text")
        got = json.loads(await c.hook("PostToolBatch", session="cop-1"))

    assert "secret-free text" in got["hookSpecificOutput"]["additionalContext"]


COPILOT_ENV = {"COPILOT_AGENT_SESSION_ID": "cop-1"}


async def test_copilot_sends_with_the_session_id_of_its_environment(vault: Path) -> None:
    _enable(vault)
    async with (
        peer(vault, "agy-test", AGY_META) as a,
        peer(vault, "copilot-cli", env=COPILOT_ENV) as c,
        peer(vault, "episteme-hook-copilot") as hook,
    ):
        await a.ok("messages", action="who")
        listed = await c.ok("messages", action="who")
        agy = listed["sessions"][0]["address"]
        sent = await c.ok("messages", action="send", to=agy, body="from copilot")
        inbox_a = (await a.ok("messages", action="inbox"))["messages"]
        mine = next(
            s["address"]
            for s in (await a.ok("messages", action="who"))["sessions"]
            if s["address"].startswith("copilot.")
        )
        await a.ok("messages", action="send", to=mine, body="to copilot")
        got = json.loads(await hook.hook("PostToolBatch", session="cop-1"))
    with closing(sqlite3.connect(vault / ".index" / "messages.db")) as conn:
        keys = {row[0] for row in conn.execute("select key from sessions")}

    assert keys == {"agy||conv-agy", "copilot||cop-1"}  # the key episteme-hook.py builds
    assert listed["you"] == mine
    assert sent["recipients"] == [agy]
    assert inbox_a[0]["from"] == mine
    assert mine.startswith("copilot.fabrik.")
    assert "to copilot" in got["hookSpecificOutput"]["additionalContext"]


async def test_copilot_hook_keeps_what_does_not_fit_for_the_next_hook(vault: Path) -> None:
    _enable(vault)
    bodies = [f"part-{i} " + "word " * 790 for i in range(4)]
    async with peer(vault, "agy-test", AGY_META) as a, peer(vault, "copilot-cli") as c:
        await c.hook("UserPromptSubmit", prompt="hi", session="cop-1")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        for body in bodies:
            await a.ok("messages", action="send", to=target, body=body)
        texts = []
        for _ in range(len(bodies)):
            raw = await c.hook("PostToolBatch", session="cop-1")
            if not raw:
                break
            texts.append(json.loads(raw)["hookSpecificOutput"]["additionalContext"])

    assert len(texts) > 1
    assert "output cut" not in "".join(texts)
    assert "more waiting" in texts[0]
    for i in range(len(bodies)):
        assert sum(f"part-{i} " in text for text in texts) == 1


async def test_message_with_a_secret_is_refused(vault: Path) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await b.hook("UserPromptSubmit", prompt="hi")
        target = (await a.ok("messages", action="who"))["sessions"][0]["address"]
        err = await a.error(
            "messages", action="send", to=target, body="key AKIAIOSFODNN7EXAMPLE here"
        )

    assert err.startswith("invalid_argument:")


@pytest.mark.parametrize(
    ("config_dir", "account"),
    [
        (None, "default"),
        ("", "default"),
        ("/home/x/.claude", "default"),
        ("/home/x/.claude-proton", "proton"),
        ("/home/x/.claude-gmail2/", "gmail2"),
        ("/home/x/custom", "custom"),
    ],
)
def test_account_comes_from_the_claude_config_dir(
    monkeypatch: pytest.MonkeyPatch, config_dir: str | None, account: str
) -> None:
    from episteme.tools.messages import claude_account

    if config_dir is None:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", config_dir)

    assert claude_account() == account


async def _welcome(client: Peer, session: str) -> str:
    is_error, text = await client.call(
        "context", mode="welcome", hook_event="SessionStart", session=session
    )
    assert not is_error, text
    return text


@pytest.mark.parametrize(
    ("hook_name", "session", "prefix"),
    [("episteme-hook-agy", "conv-agy", "agy."), ("episteme-hook-copilot", "cop-1", "copilot.")],
)
async def test_welcome_registers_the_session_for_who(
    vault: Path, hook_name: str, session: str, prefix: str
) -> None:
    _enable(vault)
    async with (
        peer(vault, hook_name) as hook,
        peer(vault, "copilot-cli", env={"COPILOT_AGENT_SESSION_ID": "cop-other"}) as other,
    ):
        await _welcome(hook, session)
        sessions = (await other.ok("messages", action="who"))["sessions"]

    assert [s["address"][: len(prefix)] for s in sessions] == [prefix]


async def test_welcome_does_not_create_the_store_when_messages_are_disabled(vault: Path) -> None:
    async with peer(vault, "episteme-hook-agy") as hook:
        text = await _welcome(hook, "conv-agy")

    assert text
    assert not (vault / ".index" / "messages.db").exists()


async def test_welcome_does_not_register_a_project_left_out_of_messages(vault: Path) -> None:
    _enable(vault, 'projects = ["other"]')
    async with peer(vault, "episteme-hook-agy") as hook:
        await _welcome(hook, "conv-agy")

    path = vault / ".index" / "messages.db"
    if path.exists():
        with closing(sqlite3.connect(path)) as conn:
            assert list(conn.execute("select key from sessions")) == []


@pytest.mark.parametrize(("source", "linked"), [("clear", True), ("resume", False)])
async def test_welcome_after_clear_links_the_old_session_to_the_new_one(
    vault: Path, source: str, linked: bool
) -> None:
    _enable(vault)
    async with peer(vault, "claude-code") as b, peer(vault, "agy-test", AGY_META) as a:
        await _welcome(b, "claude-old")
        old = (await b.ok("messages", action="who"))["you"]
        is_error, text = await b.call(
            "context", mode="welcome", hook_event="SessionStart", session="claude-new",
            source=source,
        )  # fmt: skip
        assert not is_error, text
        new = (await b.ok("messages", action="who"))["you"]
        listed = {s["address"]: s for s in (await a.ok("messages", action="who"))["sessions"]}
        sent = await a.ok("messages", action="send", to=old, body="still there?")

    assert old != new
    assert listed[old].get("replaced_by") == (new if linked else None)
    assert "replaced_by" not in listed[new]
    warnings = sent.get("warnings", [])
    assert [w.get("replaced_by") for w in warnings] == ([new] if linked else [])
