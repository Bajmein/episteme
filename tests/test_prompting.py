"""prompting.py: reminders, recall by prompt and nudges (unit and stdio integration)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import mcp_client

from episteme import memory, prompting
from episteme.engine import Engine
from episteme.prompting import SessionState
from episteme.vault import Recall

pytestmark = pytest.mark.anyio


def hook_text(raw: str) -> str:
    """Text a hook call delivers: the plain string or the additionalContext of the JSON envelope."""
    if raw.startswith("{"):
        return json.loads(raw)["hookSpecificOutput"]["additionalContext"]
    return raw


@pytest.fixture
def engine(vault: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPISTEME_TODAY", "2026-10-22")
    eng = Engine(vault, "fabrik")
    eng.index.refresh()
    yield eng
    eng.index.conn.close()


def _remember(engine: Engine, title: str, body: str = "Cuerpo sin relevancia.", **kw) -> str:
    res = memory.remember(engine, "decision", title, body, "fabrik", force=True, **kw)
    return res["path"]


def test_overdue_block(engine: Engine) -> None:
    text, entries = prompting.overdue_block(engine, "fabrik")
    lines = text.splitlines()
    assert lines[0].startswith("episteme · recordatorios vencidos")
    assert lines[1].startswith("- [2026-10-21] Correr las trigger queries")
    assert entries and entries[0]["kind"] == "reminder" and entries[0]["score"] is None


def test_overdue_block_empty(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EPISTEME_TODAY", "2000-01-01")
    assert prompting.overdue_block(engine, "fabrik") == ("", [])


def test_recall_title_word(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    text, entries = prompting.recall(engine, "¿qué con zorbflux?", "fabrik", SessionState(), set())
    assert path in text and text.startswith("episteme · memorias que pueden venir al caso")
    assert [e["path"] for e in entries] == [path]
    assert entries[0]["kind"] == "recall"


def test_recall_body_only_does_not_suggest(engine: Engine) -> None:
    _remember(engine, "Otra cosa distinta", body="Aquí vive zorbflux en el cuerpo.")
    assert prompting.recall(engine, "zorbflux", "fabrik", SessionState(), set()) == ("", [])


def test_recall_many_terms_need_second_term(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    _remember(engine, "Sin titulo comun", body="Menciona quuxplo, wibblor y snarfel.")
    prompt = "zorbflux quuxplo wibblor snarfel"
    assert prompting.recall(engine, prompt, "fabrik", SessionState(), set()) == ("", [])
    other = _remember(engine, "Zorbflux con quuxplo", body="Menciona wibblor y snarfel.")
    text, _ = prompting.recall(engine, prompt, "fabrik", SessionState(), set())
    assert other in text
    assert path not in text


def test_recall_tag_and_keywords_count_as_title(engine: Engine) -> None:
    tagged = _remember(engine, "Nota con etiqueta", tags=["zorbtag"])
    text, _ = prompting.recall(engine, "zorbtag", "fabrik", SessionState(), set())
    assert tagged in text
    kw = _remember(engine, "Nota con claves", body="Habla de quuxkey.")
    f = engine.vault.resolve(kw)
    content = f.read_text(encoding="utf-8")
    content = content.replace("\nstatus:", "\nkeywords: [quuxkey]\nstatus:", 1)
    f.write_text(content, encoding="utf-8", newline="")
    engine.index.reindex(kw)
    text, _ = prompting.recall(engine, "quuxkey", "fabrik", SessionState(), set())
    assert kw in text


def test_recall_word_only_in_keywords(engine: Engine) -> None:
    # keywords go into the FTS title column, so a word that is nowhere else still counts
    path = _remember(engine, "Nota sin la palabra", keywords=["zorbkwonly"])
    text, _ = prompting.recall(engine, "zorbkwonly", "fabrik", SessionState(), set())
    assert path in text


def test_recall_no_repeat_skip_command_and_literal(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    st = SessionState()
    assert path in prompting.recall(engine, "zorbflux", "fabrik", st, set())[0]
    assert prompting.recall(engine, "zorbflux", "fabrik", st, set()) == ("", [])
    assert prompting.recall(engine, "zorbflux", "fabrik", SessionState(), {path}) == ("", [])
    assert path in prompting.recall(engine, "/review zorbflux", "fabrik", SessionState(), set())[0]
    assert prompting.recall(engine, "/zorbflux", "fabrik", SessionState(), set()) == ("", [])
    assert prompting.recall(engine, "${prompt}", "fabrik", SessionState(), set()) == ("", [])


NOTIFICATION = (
    "<task-notification>\n<task-id>b1</task-id>\n"
    '<summary>Background command "zorbflux" completed</summary>\n</task-notification>'
)


@pytest.mark.parametrize(
    "prompt",
    [
        NOTIFICATION,
        "Another Claude session sent a message: "
        '<agent-message from="x">zorbflux listo</agent-message>',
        "This session is being continued from a previous conversation that ran out of context. "
        "zorbflux",
        "  <task-notification>zorbflux",
        '<cross-session-message from="x">zorbflux listo</cross-session-message>',
        '  <cross-session-message from="x">zorbflux listo</cross-session-message>',
    ],
)
def test_recall_skips_messages_from_claude_code(engine: Engine, prompt: str) -> None:
    _remember(engine, "Zorbflux dicta el formato")

    assert prompting.recall(engine, prompt, "fabrik", SessionState(), set()) == ("", [])


def test_recall_keeps_reply_terms_for_the_next_real_message(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    st = SessionState(prompt_had_terms=True)
    prompting.keep_reply(st, "Revisé `zorbflux.toml`.")

    skipped = prompting.recall(engine, NOTIFICATION, "fabrik", st, set())
    kept = list(st.reply_terms)
    text, _ = prompting.recall(engine, "[Image #1]", "fabrik", st, set())

    assert skipped == ("", [])
    assert "zorbflux" in kept
    assert path in text


def _remember_in(engine: Engine, project: str, title: str) -> str:
    res = memory.remember(engine, "decision", title, "Cuerpo sin relevancia.", project, force=True)
    return res["path"]


def _group(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine.vault.config, "recall", Recall(groups=(("fabrik", "hermano"),)))


def test_recall_sibling_memory_named_when_grouped(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _group(engine, monkeypatch)
    sibling = _remember_in(engine, "hermano", "Zorbflux dicta el formato")
    outsider = _remember_in(engine, "ajeno", "Zorbflux en otro proyecto")

    text, _ = prompting.recall(engine, "zorbflux", "fabrik", SessionState(), set())

    assert sibling in text and "[decision p4 · hermano]" in text
    assert outsider not in text


def _ignore_zorbflux(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine.vault.config, "recall", Recall(ignore=frozenset({"zorbflux"})))


def test_recall_skips_an_ignored_word(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    _ignore_zorbflux(engine, monkeypatch)
    _remember(engine, "Zorbflux dicta el formato")

    got = prompting.recall(engine, "sobre zorbflux", "fabrik", SessionState(), set())

    assert got == ("", [])


def test_recall_skips_an_ignored_word_of_the_reply(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ignore_zorbflux(engine, monkeypatch)
    _remember(engine, "Zorbflux dicta el formato")
    st = SessionState()
    st.reply_terms = ["zorbflux"]

    got = prompting.recall(engine, "[Image #1]", "fabrik", st, set())

    assert got == ("", [])


def test_recall_sibling_memory_hidden_without_groups(engine: Engine) -> None:
    _remember_in(engine, "hermano", "Zorbflux dicta el formato")

    assert prompting.recall(engine, "zorbflux", "fabrik", SessionState(), set()) == ("", [])


def test_recall_caps_foreign_memories_when_many_match(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _group(engine, monkeypatch)
    for title in ("Alfazorb uno", "Alfazorb dos", "Betazorb uno", "Betazorb dos", "Gammazorb"):
        _remember_in(engine, "hermano", title)
    local = _remember(engine, "Gammazorb local")

    _, entries = prompting.recall(
        engine, "alfazorb betazorb gammazorb", "fabrik", SessionState(), set()
    )

    paths = [e["path"] for e in entries]
    assert local in paths
    assert len([p for p in paths if "/hermano/" in p]) == prompting.RECALL_FOREIGN_MAX


def test_recall_scope_lists_siblings_once() -> None:
    groups = (("a", "b"), ("c", "a", "b", "d"), ("x", "y"))

    assert prompting._recall_scope(groups, "a") == ["a", "b", "c", "d", "_shared"]
    assert prompting._recall_scope(groups, "z") == ["z", "_shared"]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Escribe a ana.perez@ejemplo.com hoy", {"perez", "ejemplo"}),
        ("revisa src/zorbdir/config luego", {"zorbdir", "config"}),
        ("el archivo zorbflux.toml dice", {"zorbflux", "toml"}),
        ("usa `snarfel run` ya", {"snarfel", "run"}),
        ("Zorbtest habló con Quuxman sobre eso", {"quuxman"}),
    ],
)
def test_reply_terms_keep_identifiers(reply: str, expected: set[str]) -> None:
    terms = prompting._reply_terms(reply)

    assert expected <= set(terms)
    assert "zorbtest" not in terms and "hablo" not in terms and "dice" not in terms


@pytest.mark.parametrize("reply", ["${last_assistant_message}", "", "todo en minúscula aquí"])
def test_reply_terms_empty_when_nothing_to_keep(reply: str) -> None:
    assert prompting._reply_terms(reply) == []


def test_reply_terms_cut_at_limit() -> None:
    reply = " ".join(f"`zorb{chr(97 + i)}{chr(97 + i)}x`" for i in range(26))

    assert len(prompting._reply_terms(reply)) == prompting.REPLY_TERMS


def test_recall_uses_reply_terms_once_when_prompt_has_none(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    st = SessionState(prompt_had_terms=True)
    prompting.keep_reply(st, "Revisé `zorbflux.toml` y está bien.")

    text, _ = prompting.recall(engine, "[Image #1]", "fabrik", st, set())

    assert path in text
    assert st.reply_terms == []


def test_reply_terms_only_follow_a_message_with_content(engine: Engine) -> None:
    _remember(engine, "Zorbflux dicta el formato")
    second = _remember(engine, "Quuxplorer dicta el correo")
    _remember(engine, "Blarvnax dicta el tono")
    st = SessionState()
    prompting.recall(engine, "Revisa zorbflux", "fabrik", st, set())
    prompting.keep_reply(st, "Mira `quuxplorer.toml`.")

    text, _ = prompting.recall(engine, "Sí lo hice, pero sale esto", "fabrik", st, set())
    assert second in text

    prompting.keep_reply(st, "Mira `blarvnax.toml`.")

    assert prompting.recall(engine, "Responde solo OK.", "fabrik", st, set()) == ("", [])
    assert st.reply_terms == []

    prompting.recall(engine, "OK", "fabrik", st, set())
    prompting.keep_reply(st, "Mira `blarvnax.toml`.")

    assert st.reply_terms == []


def test_recall_repeats_after_ten_messages(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    st = SessionState(prompts=3)
    assert path in prompting.recall(engine, "zorbflux", "fabrik", st, set())[0]

    st.prompts = 3 + prompting.RECALL_AGAIN_AFTER - 1
    assert prompting.recall(engine, "zorbflux", "fabrik", st, set()) == ("", [])
    st.prompts = 3 + prompting.RECALL_AGAIN_AFTER
    assert path in prompting.recall(engine, "zorbflux", "fabrik", st, set())[0]


def test_recall_never_repeats_a_welcome_memory(engine: Engine) -> None:
    path = _remember(engine, "Zorbflux dicta el formato")
    st = SessionState(prompts=50, delivered={path})

    assert prompting.recall(engine, "zorbflux", "fabrik", st, set()) == ("", [])


def test_nudge() -> None:
    st = SessionState(baseline=prompting.WRITES)
    st.prompts = 7
    assert prompting.nudge(st) == ""
    st.prompts = 8
    assert "aún no se ha guardado ninguna memoria" in prompting.nudge(st)
    st.prompts = 9
    assert prompting.nudge(st) == ""


def test_nudge_not_shown_after_remember() -> None:
    st = SessionState(baseline=prompting.WRITES, prompts=8)
    prompting.WRITES += 1
    assert prompting.nudge(st) == ""


async def test_integration_cadence(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        first = await c.ok("context", mode="welcome", session="cad")
        assert first["already_sent"] is False
        assert "Correr las trigger queries" in first["text"]
        for n in range(2, 12):
            r = await c.ok("context", mode="welcome", session="cad")
            assert r["already_sent"] is True
            if n == 8:
                assert "aún no se ha guardado ninguna memoria" in r["text"]
            elif n == 11:
                assert r["text"].startswith("episteme · recordatorios vencidos")
                assert r["entries"][0]["kind"] == "reminder"
            else:
                assert r == {"text": "", "entries": [], "already_sent": True}
        raw = await c.ok("context", mode="welcome", session="cad", hook_event="SessionStart")
        assert "episteme · memoria de fabrik" in hook_text(raw)


async def test_integration_recall(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        await c.ok("context", mode="welcome", session="rec")
        made = await c.ok(
            "remember", type="decision", title="Zorbflux dicta el formato", body="Sin más."
        )
        r = await c.ok("context", mode="welcome", session="rec", prompt="sobre zorbflux")
        assert made["path"] in r["text"]
        assert [e["kind"] for e in r["entries"]] == ["recall"]
        again = await c.ok("context", mode="welcome", session="rec", prompt="sobre zorbflux")
        assert again["text"] == ""


async def test_integration_recall_ignores_configured_word(vault: Path) -> None:
    toml = vault / "episteme.toml"
    extra = '\n[recall]\nignore = ["Zorbflux"]\n'
    toml.write_text(toml.read_text(encoding="utf-8") + extra, encoding="utf-8", newline="")
    async with mcp_client(vault, today="2026-10-22") as c:
        await c.ok("context", mode="welcome", session="ign")
        await c.ok("remember", type="decision", title="Zorbflux dicta el formato", body="Sin más.")
        r = await c.ok("context", mode="welcome", session="ign", prompt="sobre zorbflux")
        assert r["text"] == ""


async def test_integration_stop_keeps_reply_for_next_recall(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        await c.ok("context", mode="welcome", session="st")
        made = await c.ok(
            "remember", type="decision", title="Zorbflux dicta el formato", body="Sin más."
        )
        await c.ok(
            "remember", type="decision", title="Quuxplorer dicta el correo", body="Sin más."
        )
        await c.ok("context", mode="welcome", session="st", prompt="sobre quuxplorer")

        stop = await c.ok(
            "context",
            mode="welcome",
            session="st",
            hook_event="Stop",
            prompt="Revisé `zorbflux.toml` y queda así.",
        )
        r = await c.ok("context", mode="welcome", session="st", prompt="[Image #1]")

        assert stop == ""
        assert made["path"] in r["text"]


async def test_integration_recall_skips_task_notification(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        await c.ok("context", mode="welcome", session="tn", prompt="hola")
        made = await c.ok(
            "remember", type="decision", title="Zorbflux dicta el formato", body="Sin más."
        )

        skipped = await c.ok("context", mode="welcome", session="tn", prompt=NOTIFICATION)
        r = await c.ok("context", mode="welcome", session="tn", prompt="zorbflux")

        assert made["path"] not in skipped["text"]
        assert made["path"] in r["text"]


async def test_integration_stop_before_welcome_keeps_it(vault: Path) -> None:
    async with mcp_client(vault, today="2026-10-22") as c:
        stop = await c.ok(
            "context", mode="welcome", session="early", hook_event="Stop", prompt="Hola."
        )
        raw = await c.ok(
            "context", mode="welcome", session="early", hook_event="UserPromptSubmit", prompt="x"
        )

        assert stop == ""
        assert "episteme · memoria de fabrik" in hook_text(raw)
