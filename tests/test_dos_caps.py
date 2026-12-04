"""Quadratic scans and caps (w.5): time on large input and equivalence with the old behaviour."""

from __future__ import annotations

import re
import time

import pytest

from episteme import markdown, prompting

BIG = 200_000
TIME_LIMIT = 0.5

# The pre-fix patterns and loop, kept to prove that normal input gives the same result.
OLD_IDENTIFIER = re.compile(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|`[^`\n]+`|[\w.~-]*/[\w./-]+|\w[\w-]*(?:\.\w[\w-]*)+"
)
OLD_INLINE_CODE = re.compile(r"(`+)(.+?)\1")


def _old_split_comments(line: str, in_comment: bool) -> tuple[str, str, bool]:
    code = [m.span() for m in OLD_INLINE_CODE.finditer(line)]
    visible: list[str] = []
    hidden: list[str] = []
    start = 0
    for m in re.finditer("%%", line):
        if any(a <= m.start() < b for a, b in code):
            continue
        (hidden if in_comment else visible).append(line[start : m.start()])
        in_comment = not in_comment
        start = m.end()
    (hidden if in_comment else visible).append(line[start:])
    return " ".join(visible), " ".join(hidden), in_comment


def _elapsed(fn, *args) -> float:  # type: ignore[no-untyped-def]
    t0 = time.perf_counter()
    fn(*args)
    return time.perf_counter() - t0


NORMAL_REPLIES = [
    "Edited src/episteme/prompting.py and tests/test_prompting.py, see docs/tools.md.",
    "Mail ana.perez@example.com about the v0.37.0 release at example.org/page.",
    "Run `uv run pytest -n auto` then check pyproject.toml and ~/.config/x.toml.",
    "The Engine and the Vault talk to session-store.py; Alice wrote a-b.c-d.e too.",
    "plain words without identifiers at all",
    "(src/a.py), [docs/x.md] and <foo.bar>; also `a.b` and name.with.dots.",
    "Ends with a dot. And a path /abs/path/file.txt, plus x.y.z.",
]


@pytest.mark.parametrize("reply", NORMAL_REPLIES)
def test_identifier_matches_like_the_old_pattern_on_normal_text(reply: str) -> None:
    new = [m.group() for m in prompting._IDENTIFIER.finditer(reply)]

    assert new == [m.group() for m in OLD_IDENTIFIER.finditer(reply)]


@pytest.mark.parametrize(
    "text",
    ["a" * BIG + ".", "a-" * (BIG // 2), "a." * (BIG // 2), "a" * BIG + "@", "a/" * (BIG // 2)],
)
def test_identifier_scan_is_linear(text: str) -> None:
    assert _elapsed(lambda: list(prompting._IDENTIFIER.finditer(text))) < TIME_LIMIT


@pytest.mark.parametrize("text", ["a" * BIG + ".", "a-" * (BIG // 2), "word " * (BIG // 5)])
def test_reply_and_recall_terms_are_fast_on_large_input(text: str) -> None:
    assert _elapsed(prompting._reply_terms, text) < TIME_LIMIT
    assert _elapsed(prompting._recall_terms, text) < TIME_LIMIT


def test_reply_and_recall_terms_cut_their_input_at_prompt_max() -> None:
    tail = "x" * prompting.PROMPT_MAX + " zzfinal.name"

    assert "zzfinal" not in prompting._reply_terms(tail)
    assert "zzfinal" not in prompting._recall_terms(tail)


@pytest.mark.parametrize(
    ("line", "in_comment"),
    [
        ("plain text", False),
        ("a %% hidden %% b", False),
        ("a `%%` b %% c", False),
        ("tail of comment %% visible", True),
        ("`x` %% `y` %% z `%%`", False),
        ("``a`b`` %% c ``%%`` %%", False),
        ("%%%%%%", False),
    ],
)
def test_split_comments_matches_the_old_loop(line: str, in_comment: bool) -> None:
    assert markdown._split_comments(line, in_comment) == _old_split_comments(line, in_comment)


def test_split_comments_is_linear_with_many_code_spans_and_markers() -> None:
    line = "`a` %% " * 30_000

    assert _elapsed(markdown._split_comments, line, False) < TIME_LIMIT


@pytest.mark.parametrize(
    "text",
    [
        "no code here",
        "use `a` and `b` and ``c`d`` ok",
        "`one` text ```two``` text",
        "unclosed `tick and `closed` after",
        "multi\nline `a\nb` `c`",
        "`` `x` ``",
    ],
)
def test_strip_inline_code_matches_the_old_regex_on_normal_text(text: str) -> None:
    old = OLD_INLINE_CODE.sub(lambda m: " " * len(m.group(0)), text)

    assert markdown._strip_inline_code(text) == old


@pytest.mark.parametrize(
    "text",
    ["`" * BIG, "`a" * (BIG // 2), "`" * BIG + "a", "`a`" * (BIG // 3), "``a" * (BIG // 3)],
)
def test_inline_code_scan_is_linear(text: str) -> None:
    assert _elapsed(markdown._strip_inline_code, text) < TIME_LIMIT
