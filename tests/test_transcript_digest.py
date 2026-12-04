"""The extractor's transcript digest script (plugin/skills/sesion/scripts/transcript_digest.py)."""

from __future__ import annotations

import io
import json
import re
import runpy
import sys
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[1] / "plugin/skills/sesion/scripts/transcript_digest.py"


@pytest.fixture
def digest() -> dict[str, Any]:
    return runpy.run_path(str(SCRIPT))


def _user(ts: str, content: Any, **extra: Any) -> dict[str, Any]:
    message = {"role": "user", "content": content}
    return {"type": "user", "timestamp": ts, "message": message, **extra}


def _assistant(ts: str, *blocks: dict[str, Any]) -> dict[str, Any]:
    message = {"role": "assistant", "content": list(blocks)}
    return {"type": "assistant", "timestamp": ts, "message": message}


RECORDS = [
    _user("2026-11-18T10:00:00Z", "Arregla el bug del gate"),
    _assistant(
        "2026-11-18T10:00:05Z",
        {"type": "text", "text": "Miro el código."},
        {"type": "tool_use", "name": "Bash", "input": {"command": "uv run pytest " + "x" * 300}},
        {"type": "tool_use", "name": "Read", "input": {"file_path": "/repo/src/gate.py"}},
    ),
    _user(
        "2026-11-18T10:00:10Z",
        [
            {"type": "tool_result", "content": "ok, todo bien", "is_error": False},
            {"type": "tool_result", "content": "Traceback: boom", "is_error": True},
        ],
    ),
    _user("2026-11-18T10:01:00Z", "<system-reminder>ruido</system-reminder>Sigue con los tests"),
    _user("2026-11-18T10:01:30Z", "<local-command-stdout>salida</local-command-stdout>"),
    _user("2026-11-18T10:01:40Z", "meta", isMeta=True),
    _user(
        "2026-11-18T10:02:00Z",
        "<analysis>borrador</analysis>\n\nResumen: el gate ya bloquea.",
        isCompactSummary=True,
    ),
    {"type": "system", "timestamp": "2026-11-18T10:03:00Z", "content": "x"},
]


def _transcript(tmp_path: Path, records: list[dict[str, Any]] = RECORDS) -> Path:
    path = tmp_path / ".claude-x" / "projects" / "-repo" / "abc.jsonl"
    path.parent.mkdir(parents=True)
    lines = [json.dumps(r, ensure_ascii=False) for r in records] + ["no es json"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _run(digest: dict[str, Any], capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = digest["main"](list(argv))
    return code, capsys.readouterr().out


def test_digest_keeps_messages_calls_errors_and_summary(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(digest, capsys, str(_transcript(tmp_path)))

    assert code == 0
    assert "- desde: 2026-11-18T10:00:00Z" in out and "- hasta: 2026-11-18T10:02:00Z" in out
    assert "**Persona:** Arregla el bug del gate" in out
    assert "**Asistente:** Miro el código." in out
    assert "- Read(/repo/src/gate.py)" in out
    assert "- Bash(uv run pytest " + "x" * 106 + " […])" in out
    assert "- error: Traceback: boom" in out and "todo bien" not in out
    assert "**Persona:** Sigue con los tests" in out
    assert "ruido" not in out and "salida" not in out and "meta" not in out
    assert "Resumen: el gate ya bloquea." in out and "borrador" not in out


def test_digest_clips_long_messages(digest: dict[str, Any]) -> None:
    [line] = digest["entries"](_user("2026-11-18T10:00:00Z", "a" * 3000))

    assert line == "**Persona:** " + "a" * 2000 + " […]"


@pytest.mark.parametrize(
    ("since", "first"),
    [("2026-11-18T10:00:30+00:00", "Sigue con los tests"), ("inicio", "Arregla el bug")],
)
# @CodeScene(disable:"Excess Number of Function Arguments")
def test_digest_window_since(
    tmp_path: Path,
    digest: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    since: str,
    first: str,
) -> None:
    _, out = _run(digest, capsys, str(_transcript(tmp_path)), "--since", since)

    assert out.split("**Persona:** ", 1)[1].startswith(first)


def test_digest_says_nothing_new_after_the_last_entry(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    _, out = _run(digest, capsys, str(_transcript(tmp_path)), "--since", "2026-11-18T11:00:00")

    assert out.strip() == "sin novedades"


def test_digest_keeps_the_newest_entries_within_max_chars(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    records = [
        _user(f"2026-11-18T10:{i:02d}:00Z", f"mensaje {i:02d} " + "z" * 80) for i in range(20)
    ]

    _, out = _run(digest, capsys, str(_transcript(tmp_path, records)), "--max-chars", "500")

    assert "entradas anteriores omitidas]" in out and "mensaje 19" in out
    assert "mensaje 00" not in out and "- entradas: 20" in out


@pytest.mark.parametrize(
    "name",
    ["outside/abc.jsonl", ".claude/projects/-repo/abc.txt", "other/projects/-repo/abc.jsonl"],
)
def test_digest_refuses_a_path_outside_projects(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str], name: str
) -> None:
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_text("{}\n", encoding="utf-8")

    code, out = _run(digest, capsys, str(path))

    assert code == 2 and out == ""


def test_digest_prints_utf8_on_a_cp1252_stdout(
    tmp_path: Path, digest: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = io.BytesIO()
    stdout = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    records = [_user("2026-11-18T10:00:00Z", "paso a → b ✓")]

    code = digest["main"]([str(_transcript(tmp_path, records))])
    stdout.flush()

    assert code == 0 and "paso a → b ✓" in raw.getvalue().decode("utf-8")


def test_digest_refuses_a_bad_since(tmp_path: Path, digest: dict[str, Any]) -> None:
    with pytest.raises(SystemExit, match="--since"):
        digest["main"]([str(_transcript(tmp_path)), "--since", "ayer"])


_OLD_NOISE = re.compile(
    r"<(system-reminder|local-command-[a-z-]+|task-notification)>.*?</\1>", re.DOTALL
)


@pytest.mark.parametrize(
    "text",
    [
        "plain",
        "a<system-reminder>x\ny</system-reminder>b",
        "<local-command-stdout>o</local-command-stdout> k <task-notification>n</task-notification>",
        "<system-reminder>unclosed and <task-notification>t</task-notification> tail",
        "<system-reminder>a</system-reminder><system-reminder>b</system-reminder>c",
        "<system-reminder>a<system-reminder>b</system-reminder> c</system-reminder>",
        "<local-command-x>a</local-command-y> b</local-command-x>",
        "</system-reminder> stray <other>kept</other>",
    ],
)
def test_strip_noise_matches_the_old_regex(digest: dict[str, Any], text: str) -> None:
    assert digest["_strip_noise"](text) == _OLD_NOISE.sub("", text)


@pytest.mark.parametrize(
    "text",
    [
        "<system-reminder>" * 12_000,
        "<system-reminder>x" * 12_000,
        "<local-command-a>" + "<" * 200_000,
        "<system-reminder></task-notification>" * 6_000,
    ],
)
def test_strip_noise_is_linear_on_hostile_input(digest: dict[str, Any], text: str) -> None:
    started = time.monotonic()

    digest["_strip_noise"](text[:200_000])

    assert time.monotonic() - started < 0.5


_REJECTED_TEXT = (
    "The user doesn't want to proceed with this tool use. The tool use was rejected "
    "(eg. if it was a file edit, the new_string was NOT written to the file). "
    "STOP what you are doing and wait for the user to tell you how to proceed."
)
_PLAN = [
    _assistant(
        "2026-11-18T11:00:00Z",
        {"type": "tool_use", "name": "ExitPlanMode", "input": {"plan": "p", "planFilePath": "x"}},
    ),
    _user(
        "2026-11-18T11:00:01Z",
        [{"type": "tool_result", "content": _REJECTED_TEXT, "is_error": True}],
    ),
    _user("2026-11-18T11:00:02Z", "[Request interrupted by user for tool use]"),
]


def _plan_digest(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str], *after: Any
) -> str:
    return _run(digest, capsys, str(_transcript(tmp_path, [*_PLAN, *after])))[1]


def test_digest_collapses_approved_plan_with_clean_context(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    out = _plan_digest(tmp_path, digest, capsys)

    assert "- ExitPlanMode: plan aprobado con contexto limpio" in out
    assert "- error:" not in out
    assert "[Request interrupted" not in out
    assert "- ExitPlanMode()" not in out


def test_digest_collapses_plan_before_ignored_records(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    ignored = [
        {"type": "system", "timestamp": "2026-11-18T11:00:03Z", "content": "x"},
        _user("2026-11-18T11:00:04Z", "meta", isMeta=True),
    ]
    out = _plan_digest(tmp_path, digest, capsys, *ignored)

    assert "- ExitPlanMode: plan aprobado con contexto limpio" in out
    assert "- error:" not in out


def test_digest_keeps_rejected_plan_followed_by_the_person(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    out = _plan_digest(tmp_path, digest, capsys, _user("2026-11-18T11:00:05Z", "Cambia el paso 2"))

    assert "- error: The user doesn't want to proceed" in out
    assert "[Request interrupted by user for tool use]" in out
    assert "plan aprobado con contexto limpio" not in out


def test_digest_keeps_rejection_with_feedback(
    tmp_path: Path, digest: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    said = _REJECTED_TEXT + " To tell you how to proceed, the user said: use B"
    feedback = _user(
        "2026-11-18T11:00:01Z", [{"type": "tool_result", "content": said, "is_error": True}]
    )
    path = _transcript(tmp_path, [_PLAN[0], feedback, _PLAN[2]])
    out = _run(digest, capsys, str(path))[1]

    assert "the user said: use B" in out
    assert "plan aprobado con contexto limpio" not in out
