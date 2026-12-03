"""How the hook's ``render`` puts a notice next to the answer, for Claude Code and agy."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "plugin" / "hooks" / "episteme-hook.py"
_SPEC = importlib.util.spec_from_file_location("episteme_hook", SCRIPT)
assert _SPEC and _SPEC.loader
HOOK = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(HOOK)

VERSION_NOTICE = "episteme v9.0.0 disponible (tienes v0.1.0): actualiza"
MESSAGE_LINE = "› Message from a (urgent)"


def test_claude_keeps_the_answers_context_next_to_the_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    welcome = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "hi"}}

    out = json.loads(HOOK.render("claude", welcome, VERSION_NOTICE))

    assert out == {**welcome, "systemMessage": VERSION_NOTICE}


def test_agy_joins_the_version_and_a_message_notice_into_one_error_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = {
        "hookSpecificOutput": {"additionalContext": "episteme · messages: 1 new"},
        "systemMessage": MESSAGE_LINE,
    }

    async def call_context(client, params, calls):
        return [json.dumps(message), json.dumps({"text": "hello"})], "9.0.0"

    monkeypatch.setattr(HOOK, "call_context", call_context)
    monkeypatch.setattr(HOOK, "shows_notices", lambda client: True)
    monkeypatch.setattr(HOOK, "update_notice", lambda installed: VERSION_NOTICE)

    out, notice = HOOK._answer("agy", None, {"mode": "welcome"}, {"mode": "messages"})
    steps = json.loads(HOOK.render("agy", out, notice))["injectSteps"]

    errors = [step["errorMessage"] for step in steps if "errorMessage" in step]
    assert len(errors) == 1
    (error,) = errors
    assert set(error) == {"userMessage"}  # agy drops the whole output if it has metadata
    text = error["userMessage"]
    assert text.count(HOOK.NOTICE_PREFIX) == 1 and text.startswith(HOOK.NOTICE_PREFIX)
    assert VERSION_NOTICE in text and MESSAGE_LINE in text
