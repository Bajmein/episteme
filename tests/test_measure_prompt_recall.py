"""scripts/measure_prompt_recall.py: what the per-message recall delivers and whether it is read."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest
from conftest import FIXTURES

from episteme import prompting

SCRIPT = Path(__file__).parents[1] / "scripts/measure_prompt_recall.py"
# Title «Serena usa ty 0.0.89», tag pieza/serena.
MEMORY = "memory/fabrik/decisions/2026-10-02-serena-ty.md"
HEADER = "episteme · memorias que pueden venir al caso (ábrelas con read si aplican):"
READ_TOOL = "mcp__plugin_episteme_episteme__read"


def _script():
    spec = importlib.util.spec_from_file_location("measure_prompt_recall", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Transcript:
    """Builds the entries of one Claude Code transcript, each child of the one before."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def _add(self, entry: dict) -> str:
        uuid = f"u{len(self.entries)}"
        parent = self.entries[-1]["uuid"] if self.entries else None
        at = f"2026-12-01T10:00:{len(self.entries):02d}.000Z"
        self.entries.append({**entry, "uuid": uuid, "parentUuid": parent, "timestamp": at})
        return uuid

    def user(self, text: str) -> str:
        return self._add({"type": "user", "message": {"role": "user", "content": text}})

    def tool_result(self) -> str:
        block = {"type": "tool_result", "tool_use_id": "t", "content": "ok"}
        return self._add({"type": "user", "message": {"role": "user", "content": [block]}})

    def attachment(self, kind: str, **fields: object) -> str:
        return self._add({"type": "attachment", "attachment": {"type": kind, **fields}})

    def recall(self, path: str = MEMORY, project: str = "") -> str:
        tag = f" · {project}" if project else ""
        line = f"- [decision p5{tag}] Serena usa ty 0.0.89 ({path}) — Serena con ty."
        attachment = {
            "type": "hook_additional_context",
            "hookEvent": "UserPromptSubmit",
            "content": [f"{HEADER}\n{line}"],
        }
        return self._add({"type": "attachment", "attachment": attachment})

    def _assistant(self, block: dict) -> str:
        message = {"role": "assistant", "content": [block]}
        return self._add({"type": "assistant", "message": message})

    def reply(self, text: str) -> str:
        return self._assistant({"type": "text", "text": text})

    def read(self, **args: object) -> str:
        return self._assistant({"type": "tool_use", "id": "t", "name": READ_TOOL, "input": args})

    def write(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.entries)
        path.write_text(text, encoding="utf-8", newline="")
        return path


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    shutil.copytree(FIXTURES / "vault", root)
    return root


def _collect(vault: Path, projects: Path) -> list:
    return _script().collect(vault, [projects], days=0)


def test_delivery_read_in_the_same_turn_counts_as_read(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.read(note=MEMORY)
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert (d.read, d.origin, d.path, d.session) == ("turno", "persona", MEMORY, "s1")


def test_delivery_read_after_a_later_message_counts_as_read_later(
    vault: Path, tmp_path: Path
) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.reply("Listo.")
    t.user("y ahora abre la memoria")
    t.read(notes=[MEMORY])
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert d.read == "después"


def test_unread_delivery_counts_the_message_word_that_matched(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena por favor")
    t.recall()
    t.reply("Hecho.")
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert (d.read, d.terms) == ("no", ("serena",))


def test_trigger_comes_from_the_previous_reply_when_the_message_lacks_it(
    vault: Path, tmp_path: Path
) -> None:
    t = Transcript()
    t.user("empieza")
    t.reply("Edité `.serena/project.yml` para Serena.")
    t.user("sigue con eso")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert d.terms == ("serena (respuesta)",)


@pytest.mark.parametrize("prefix", prompting.HARNESS_PREFIXES[:2])
def test_recall_after_a_harness_message_is_counted_apart(
    vault: Path, tmp_path: Path, prefix: str
) -> None:
    t = Transcript()
    t.user(f"{prefix} la tarea de serena terminó")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert d.origin == "claude-code"


def test_recall_after_a_tool_result_has_no_message(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.tool_result()
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert (d.origin, d.terms) == ("sin mensaje", ("(sin término)",))


def test_message_is_found_above_other_attachments(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.attachment("auto_mode")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert (d.origin, d.terms) == ("persona", ("serena",))


def test_queued_message_counts_as_the_message_and_ends_the_turn(
    vault: Path, tmp_path: Path
) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.attachment("queued_command", prompt="y la de pyright también")
    t.read(note=MEMORY)
    t.write(tmp_path / "projects/p/s1.jsonl")

    first, *_ = _collect(vault, tmp_path / "projects")

    assert first.read == "después"


def test_recall_after_a_queued_message_takes_its_words(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("empieza")
    t.attachment("queued_command", prompt="mira lo de serena")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert (d.origin, d.terms) == ("persona", ("serena",))


def test_read_by_note_name_matches_the_delivery(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.read(note=Path(MEMORY).stem)
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert d.read == "turno"


def test_foreign_memory_keeps_its_project(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall(project="fabrik")
    t.write(tmp_path / "projects/p/s1.jsonl")

    (d,) = _collect(vault, tmp_path / "projects")

    assert d.foreign == "fabrik"


def test_subagent_transcripts_are_skipped(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.write(tmp_path / "projects/p/s1/subagents/agent-a.jsonl")

    assert _collect(vault, tmp_path / "projects") == []


def test_repeated_attachment_counts_once(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")
    t.write(tmp_path / "projects/p/s2.jsonl")

    assert len(_collect(vault, tmp_path / "projects")) == 1


def test_broken_json_line_is_skipped(vault: Path, tmp_path: Path) -> None:
    t = Transcript()
    t.user("revisa la config de serena")
    t.recall()
    path = t.write(tmp_path / "projects/p/s1.jsonl")
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write('{"type": "user", "mess')

    assert len(_collect(vault, tmp_path / "projects")) == 1


def test_main_prints_examples_only_with_show(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    t = Transcript()
    t.user("revisa la config de serena por favor")
    t.recall()
    t.write(tmp_path / "projects/p/s1.jsonl")
    args = ["--vault", str(vault), "--transcripts", str(tmp_path / "projects"), "--days", "0"]
    script = _script()

    assert script.main(args) == 0
    plain = capsys.readouterr().out
    assert script.main([*args, "--show"]) == 0
    shown = capsys.readouterr().out

    assert "| serena | 1 | 0 |" in plain
    assert "revisa la config" not in plain
    assert "revisa la config de serena por favor" in shown


def _suggest(vault: Path, tmp_path: Path, *, read_once: bool = False, flag: bool = True) -> None:
    """Run main on 5 messages that get «serena» recalled; the first one reads it if read_once."""
    t = Transcript()
    for n in range(5):
        t.user("revisa la config de serena")
        t.recall()
        if read_once and n == 0:
            t.read(note=MEMORY)
        t.reply("Hecho.")
    t.write(tmp_path / "projects/p/s1.jsonl")
    args = ["--vault", str(vault), "--transcripts", str(tmp_path / "projects"), "--days", "0"]
    if flag:
        args.append("--suggest")
    assert _script().main(args) == 0


def test_suggest_lists_words_never_read(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _suggest(vault, tmp_path)

    out = capsys.readouterr().out

    assert "- serena (5)" in out
    assert 'ignore = ["serena"]' in out


def test_suggest_is_left_out_without_the_flag(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _suggest(vault, tmp_path, flag=False)

    out = capsys.readouterr().out

    assert "[recall] ignore" not in out


def test_suggest_skips_words_read_once(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _suggest(vault, tmp_path, read_once=True)

    out = capsys.readouterr().out

    assert "- (ninguna)" in out
    assert "ignore = [" not in out


def test_suggest_skips_words_already_ignored(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    toml = vault / "episteme.toml"
    extra = '\n[recall]\nignore = ["serena"]\n'
    toml.write_text(toml.read_text(encoding="utf-8") + extra, encoding="utf-8", newline="")

    _suggest(vault, tmp_path)

    out = capsys.readouterr().out
    assert "- (ninguna)" in out
