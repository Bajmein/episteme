"""markdown.py: frontmatter, headings, tags, comments and wikilinks."""

from __future__ import annotations

import datetime as dt
import unicodedata

import pytest

from episteme.markdown import (
    clip,
    clip_at_newline,
    dump_frontmatter,
    first_sentence,
    fold_with_map,
    parse,
    parse_wikilink,
    section_text,
    slugify,
)

NOTE = """\
---
title: Demo
tags: [dominio/auth, x]
up: "[[README.index]]"
related:
  - "[[other#Part]]"
---
# Heading one

Text with #inline-tag and a link to [[target|alias]] and `[[not-a-link]]`.

%% nav:start %%
hidden words [[nav-target]]
%% nav:end %%

```python
# not a heading
[[code-link]] #code-tag
```

## Sub section
| a | [[table-target\\|shown]] |
"""


def test_parse_extracts_everything() -> None:
    note = parse(NOTE, "x/demo.md")
    assert note.fm_valid
    assert note.title == "Demo"
    assert [(h.level, h.text) for h in note.headings] == [(1, "Heading one"), (2, "Sub section")]
    assert note.headings[0].line == 8
    assert {"dominio/auth", "dominio", "x", "inline-tag"} <= set(note.tags)
    assert "code-tag" not in note.tags
    targets = {(lk.target, lk.kind) for lk in note.links}
    assert ("README.index", "up") in targets
    assert ("other", "related") in targets
    assert ("target", "body") in targets
    assert ("nav-target", "body") in targets
    assert ("table-target", "body") in targets
    assert not {"not-a-link", "code-link"} & {lk.target for lk in note.links}
    assert "hidden words" not in note.search_text
    assert "Text with" in note.search_text
    assert "title: Demo" not in note.search_text


def test_invalid_frontmatter_is_tolerated() -> None:
    note = parse("---\ndescription: a: b\n---\n# Body title\n\nbody text\n", "a.md")
    assert not note.fm_valid
    assert note.fm_error
    assert note.title == "Body title"
    assert "body text" in note.search_text


def test_impossible_date_is_invalid_not_fatal() -> None:
    note = parse("---\ncreated: 2026-02-30\n---\n# T\n\nbody\n", "a.md")
    assert not note.fm_valid
    assert note.fm_error
    assert "body" in note.search_text


def test_percent_signs_in_inline_code_do_not_open_a_comment() -> None:
    note = parse(
        '# T\n\nUse `printf "%d%%"` here.\n\n## After\n\nlater words\n\n'
        "%% hidden [[nav]] %% shown\n",
        "a.md",
    )
    assert [h.text for h in note.headings] == ["T", "After"]
    assert "later words" in note.search_text
    assert "hidden" not in note.search_text and "shown" in note.search_text
    assert "nav" in {lk.target for lk in note.links}


def test_non_mapping_frontmatter_is_invalid() -> None:
    note = parse("---\n- a\n- b\n---\ntext\n", "a.md")
    assert not note.fm_valid
    assert note.title == "a"


def test_wikilink_syntax() -> None:
    assert parse_wikilink("dest#Head|alias") == ("dest", "Head", None, "alias")
    assert parse_wikilink("dest#^block") == ("dest", None, "block", None)
    assert parse_wikilink("#Local") == ("", "Local", None, None)
    assert parse_wikilink("a/b\\|c") == ("a/b", None, None, "c")


def test_section_and_helpers() -> None:
    note = parse(NOTE, "demo.md")
    section = section_text(note, "heading ONE")
    assert section is not None
    assert section.startswith("# Heading one") and "## Sub section" in section
    sub = section_text(note, "sub section")
    assert sub is not None and sub.startswith("## Sub section")
    assert section_text(note, "missing") is None
    assert first_sentence("# T\n\nFirst one. Second one.") == "First one."
    assert slugify("Serena usa ty 0.0.89 ¡ya!") == "serena-usa-ty-0-0-89-ya"


def test_hex_colors_and_code_are_not_tags() -> None:
    text = (
        "# T\n\n#real #fff #A1B2C3 #a1b2c3ff `#inline` ``x #dbl``\n\n"
        "```css\n#fenced\n```\n\n    #indented\n    #indented2\n\n"
        "- item\n\n    #in-list-continuation\n\nend #last\n"
    )
    tags = set(parse(text, "a.md").tags)
    assert tags == {"real", "in-list-continuation", "last"}


def test_hex_letter_words_are_tags() -> None:
    text = "# T\n\n#bad #cafe #decade #FFF #aaaaaa #1f2e3d #12345\n"
    assert set(parse(text, "a.md").tags) == {"bad", "cafe", "decade"}


def test_lazy_continuation_keeps_the_list_open() -> None:
    text = "# T\n\n- a\ncontinuación\n\n    - #nested\n"
    assert parse(text, "a.md").tags == ["nested"]
    # A blank line, a heading or a plain paragraph closes the list: indented text is code.
    for text in (
        "- a\n\nparagraph\n\n    #code\n",
        "- a\n# Heading\n\n    #code\n",
        "plain\n\n    #code\n",
    ):
        assert parse(text, "a.md").tags == [], text


def test_indented_after_fence_is_not_stale_code() -> None:
    text = "# T\n\ntext\n\n```\ncode\n```\n    #after\n"
    assert "after" in parse(text, "a.md").tags


def test_frontmatter_is_one_key_per_line() -> None:
    # Without lists the whole mapping used to come out inline: {type: reminder, ...}.
    text = dump_frontmatter({"type": "reminder", "due": dt.date(2026, 10, 27)})
    assert text == "---\ntype: reminder\ndue: 2026-10-27\n---\n"
    text = dump_frontmatter({"tags": ["a/b", "c"], "related": ["[[x]]"], "m": {"k": 1}})
    assert text == "---\ntags: [a/b, c]\nrelated: ['[[x]]']\nm:\n  k: 1\n---\n"


def test_fold_with_map_matches_the_per_character_fold() -> None:
    # The ASCII fast path must give what folding one character at a time gives.
    def reference(text: str) -> tuple[str, list[int]]:
        out, index = [], []
        for i, ch in enumerate(text):
            for c in unicodedata.normalize("NFKD", ch):
                if not unicodedata.combining(c):
                    for f in c.casefold():
                        out.append(f)
                        index.append(i)
        return "".join(out), index

    samples = [
        "",
        "Plain ASCII\nText_1",
        "Añadió la decisión: ¿CÓMO?",
        "Straße ﬁn İstanbul ǅ ½",
        "e\u0301 combining, then\ttab",
        "\u0301\u0301",
        "emoji 🗺️ y … fin",
        "áéíóú" * 3 + "x",
    ]
    for text in samples:
        assert fold_with_map(text) == reference(text), text
    assert fold_with_map("Él SÍ") == ("el si", [0, 1, 2, 3, 4])
    assert fold_with_map("aßb") == ("assb", [0, 1, 1, 2])


def _alias_frontmatter(levels: int) -> str:
    lines = ["a0: &a0 [x, x]"]
    lines += [f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]" for i in range(1, levels)]
    return "---\n" + "\n".join(lines) + "\n---\n# Bomb\n"


def test_yaml_aliases_are_rejected_without_blowing_up() -> None:
    import time

    start = time.perf_counter()
    note = parse(_alias_frontmatter(25), "plans/bomb.md")

    assert time.perf_counter() - start < 1
    assert not note.fm_valid
    assert note.fm_error and "alias" in note.fm_error


def test_frontmatter_over_the_cap_is_flagged_invalid() -> None:
    note = parse("---\nbig: " + "x" * 70_000 + "\n---\n# Big\n", "plans/big.md")

    assert not note.fm_valid
    assert note.fm_error and "64 KB" in note.fm_error


@pytest.mark.parametrize(
    ("func", "text", "limit", "expected"),
    [
        (clip, "👩‍💻x", 3, "👩…"),
        (clip_at_newline, "👩‍💻x", 2, "👩"),
        (clip, "🏳️‍🌈x", 4, "🏳️…"),
        (clip, "👩‍💻xyz", 5, "👩‍💻x…"),
        (clip, "hello world", 6, "hello…"),
        (clip_at_newline, "ab\ncd", 4, "ab"),
    ],
)
def test_clip_drops_a_dangling_zwj_after_cutting(func, text, limit, expected) -> None:
    assert func(text, limit) == expected
