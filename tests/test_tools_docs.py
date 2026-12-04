"""The docs tool (status and write) through MCP: docs zones, the suite schema and the manifest."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml
from conftest import TODAY, mcp_client

from episteme.index import NOTE_MAX_BYTES

pytestmark = pytest.mark.anyio

SUITE = "docs/mise"
URL = "https://mise.jdx.dev"
PAGE = "getting-started.md"
BODY = "> ## Documentation Index\n\n# Getting started\n\nInstall mise.\n"
MANIFEST = """\
---
title: mise
type: index
status: stable
lang: en
created: 2026-10-01
updated: 2026-10-01
tags: [mise]
suite:
  upstream: ["https://mise.jdx.dev/llms.txt"]
  include: ["https://mise.jdx.dev/"]
  context7: /jdx/mise
  synced: 2026-10-10
---
# mise
"""
NEW_FIELDS = {"title": "Tasks", "type": "guide", "status": "stable", "lang": "en", "tags": []}


def _note(source: str, body: str = BODY, extra: str = "") -> str:
    return (
        f"---\ntitle: Getting started\ntype: guide\nstatus: stable\nlang: en\n"
        f"source: {source}\ncreated: 2026-10-01\nupdated: 2026-10-01\ntags: [mise]\n{extra}"
        f"---\n{body}"
    )


def _hash(body: str) -> str:
    text = body.replace("\r\n", "\n").strip() + "\n"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _fm(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])


@pytest.fixture
def suite(vault: Path) -> Path:
    """The test vault plus a docs zone docs/mise with a manifest, two pages and a bad note."""
    with (vault / "episteme.toml").open("a", encoding="utf-8") as fh:
        fh.write(f'\n[zones."{SUITE}"]\nmode = "docs"\n')
    root = vault / SUITE
    (root / "dev-tools").mkdir(parents=True)
    (root / "README.index.md").write_text(MANIFEST, encoding="utf-8")
    (root / PAGE).write_text(_note(f"{URL}/getting-started.md"), encoding="utf-8")
    (root / "dev-tools/backends.md").write_text(
        _note(f"{URL}/dev-tools/backends.md", "# Backends\n", "category: x\n").replace(
            "status: stable", "status: deprecated"
        ),
        encoding="utf-8",
    )
    (root / "draft.md").write_text("---\ntitle: Draft\n---\n# Draft\n", encoding="utf-8")
    return vault


async def test_docs_status_lists_docs_zones_with_counts(suite: Path) -> None:
    async with mcp_client(suite) as c:
        res = await c.ok("docs", action="status")

    inbox = res["suites"][0].pop("inbox")
    assert Path(inbox).parts[-4:] == (".index", "docs-inbox", "docs", "mise")
    assert not (suite / ".index" / "docs-inbox").exists()
    assert res == {
        "suites": [
            {
                "suite": SUITE,
                "notes": 3,
                "with_source": 2,
                "local": 0,
                "deprecated": 1,
                "invalid": 1,
                "manifest_valid": True,
                "upstream": [f"{URL}/llms.txt"],
                "include": [f"{URL}/"],
                "context7": "/jdx/mise",
                "synced": "2026-10-10",
                "markdown": None,
                "manual": False,
            }
        ]
    }


async def test_docs_status_pages_is_a_tsv_with_the_body_hash(suite: Path) -> None:
    async with mcp_client(suite) as c:
        res = await c.ok("docs", action="status", suite="mise", pages=True)

    assert res["suite"] == SUITE
    assert res["pages"].splitlines() == [
        f"{URL}/dev-tools/backends.md\t{_hash('# Backends')}\tdev-tools/backends.md\tdeprecated",
        f"{URL}/getting-started.md\t{_hash(BODY)}\t{PAGE}\tstable",
    ]


@pytest.mark.parametrize(
    ("suite_arg", "code"),
    [
        ("nope", "not_found:"),
        ("docs/claude-code", "read_only_zone:"),
        ("memory", "read_only_zone:"),
    ],
)
async def test_docs_tools_refuse_zones_that_are_not_docs(
    suite: Path, suite_arg: str, code: str
) -> None:
    async with mcp_client(suite) as c:
        status = await c.error("docs", action="status", suite=suite_arg)

        write = await c.error(
            "docs", action="write", suite=suite_arg, path="x.md", fields=NEW_FIELDS
        )

    assert status.startswith(code) and write.startswith(code)


async def test_docs_write_same_body_changes_nothing(suite: Path) -> None:
    page = suite / SUITE / PAGE
    before = page.stat().st_mtime_ns

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md", body=BODY
        )

    assert res == {
        "path": f"{SUITE}/{PAGE}", "created": False, "changed": False, "hash": _hash(BODY)
    }  # fmt: skip
    assert page.stat().st_mtime_ns == before


async def test_docs_write_new_body_replaces_it_and_sets_updated(suite: Path) -> None:
    new = "# Getting started\n\nInstall mise with `curl`.\n"

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md", body=new
        )

        status = await c.ok("docs", action="status", suite=SUITE, pages=True)

    page = suite / SUITE / PAGE
    assert res["changed"] is True and res["hash"] == _hash(new)
    assert page.read_text(encoding="utf-8").endswith("---\n" + new)
    assert str(_fm(page)["updated"]) == TODAY and str(_fm(page)["created"]) == "2026-10-01"
    assert f"{_hash(new)}\t{PAGE}" in status["pages"]


async def test_docs_write_creates_a_note_with_path(suite: Path) -> None:
    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite="mise",
            path="tasks/running.md",
            source=f"{URL}/tasks/running.md",
            body="# Tasks\n",
            fields={**NEW_FIELDS, "summary": "Cómo correr tareas."},
        )

    note = suite / SUITE / "tasks/running.md"
    assert res == {
        "path": f"{SUITE}/tasks/running.md",
        "created": True,
        "changed": True,
        "hash": _hash("# Tasks\n"),
    }
    fm = _fm(note)
    assert list(fm)[:2] == ["title", "summary"]
    assert fm["source"] == f"{URL}/tasks/running.md"
    assert str(fm["created"]) == TODAY == str(fm["updated"])


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"path": PAGE, "source": f"{URL}/other.md"}, "invalid_argument:"),
        ({"path": "../../plans/x.md", "source": f"{URL}/x.md"}, "outside_vault:"),
        ({"path": "/etc/x.md", "source": f"{URL}/x.md"}, "outside_vault:"),
        ({"path": "x.md", "source": f"{URL}/x.md", "fields": {"title": "X"}}, "invalid_schema:"),
        ({"path": "x.md", "fields": NEW_FIELDS}, "invalid_schema:"),
        ({"path": "x.txt", "source": f"{URL}/x.md"}, "invalid_argument:"),
        ({"source": f"{URL}/missing.md"}, "not_found:"),
        ({}, "invalid_argument:"),
    ],
)
async def test_docs_write_rejects_bad_creations(suite: Path, args: dict, code: str) -> None:
    async with mcp_client(suite) as c:
        text = await c.error("docs", action="write", suite=SUITE, body="# X\n", **args)

    assert text.startswith(code), text
    assert not (suite / SUITE / "x.md").exists()


async def test_docs_write_normalises_the_path(suite: Path) -> None:
    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            path=".//tasks/./new.md",
            source=f"{URL}/tasks/new.md",
            fields=NEW_FIELDS,
        )
        bad = await c.error(
            "docs", action="write", suite=SUITE, path="./README.index.md", fields={"suite": {}}
        )

    assert res["path"] == f"{SUITE}/tasks/new.md"
    assert bad.startswith("invalid_schema:") and "suite" in bad


async def test_docs_write_created_note_reads_back_valid_and_unchanged(suite: Path) -> None:
    args = {
        "suite": SUITE,
        "path": "tasks/again.md",
        "source": f"{URL}/tasks/again.md",
        "body": "# Again\n",
        "fields": NEW_FIELDS,
    }

    async with mcp_client(suite) as c:
        first = await c.ok("docs", action="write", **args)

        note = await c.ok("read", note=f"{SUITE}/tasks/again.md", content=False)
        second = await c.ok("docs", action="write", **args)

        status = await c.ok("docs", action="status", suite=SUITE, pages=True)

    text = (suite / SUITE / "tasks/again.md").read_text(encoding="utf-8")
    assert first["created"] is True and "&id" not in text and "*id" not in text
    assert note["fm_valid"] is True
    assert second == {**first, "created": False, "changed": False}
    assert status["invalid"] == 1  # only draft.md from the fixture
    assert "\ttasks/again.md\t" in status["pages"]


@pytest.mark.parametrize("path", [".obsidian/x.md", ".h/x.md", "a/.hidden/x.md"])
async def test_docs_write_refuses_hidden_folders(suite: Path, path: str) -> None:
    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, path=path, source=f"{URL}/x.md", fields=NEW_FIELDS
        )

    assert text.startswith("invalid_argument:"), text
    assert not (suite / SUITE / path).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
async def test_remember_refuses_a_memory_folder_linked_into_a_docs_zone(suite: Path) -> None:
    (suite / "memory/sym").symlink_to(suite / SUITE, target_is_directory=True)

    async with mcp_client(suite) as c:
        text = await c.error(
            "remember", type="lesson", title="Una lección enlazada", body="x", project="sym"
        )

    assert text.startswith("read_only_zone:") and "docs zone" in text, text
    assert not (suite / SUITE / "lessons").exists()


async def test_docs_write_refuses_a_source_another_note_has(suite: Path) -> None:
    async with mcp_client(suite) as c:
        text = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            path="dev-tools/backends.md",
            fields={"source": f"{URL}/getting-started.md"},
        )

    assert text.startswith("invalid_argument:") and PAGE in text


async def test_docs_write_refuses_source_and_path_of_different_notes(suite: Path) -> None:
    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md", path="draft.md"
        )

    assert text.startswith("invalid_argument:")


async def test_docs_write_scans_fields_but_not_the_body_for_secrets(suite: Path) -> None:
    key = "AKIA" + "IOSFODNN7EXAMPLE"

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, path=PAGE, fields={"summary": f"usa {key}"}
        )
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body=f"# Getting started\n\nexport AWS_ACCESS_KEY_ID={key}\n",
        )

    assert text.startswith("invalid_argument:") and key not in text
    assert res["changed"] is True


async def test_docs_write_deprecates_with_fields_only(suite: Path) -> None:
    page = suite / SUITE / PAGE
    body_before = page.read_text(encoding="utf-8").split("---\n", 2)[2]

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            fields={"status": "deprecated"},
        )

    assert res["changed"] is True
    assert _fm(page)["status"] == "deprecated" and str(_fm(page)["updated"]) == TODAY
    assert page.read_text(encoding="utf-8").split("---\n", 2)[2] == body_before


async def test_docs_write_replaces_the_manifest_suite_mapping(suite: Path) -> None:
    new_suite = {"upstream": [], "include": [f"{URL}/"], "context7": None, "synced": TODAY}

    async with mcp_client(suite) as c:
        await c.ok(
            "docs", action="write", suite=SUITE, path="README.index.md", fields={"suite": new_suite}
        )

        bad = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            path="README.index.md",
            fields={"suite": {"upstream": []}},
        )
        res = await c.ok("docs", action="status", suite=SUITE)

    assert bad.startswith("invalid_schema:")
    assert res["manifest_valid"] is True
    assert res["context7"] is None and res["synced"] == TODAY and res["upstream"] == []


async def test_docs_status_returns_the_optional_suite_keys(suite: Path) -> None:
    template = "https://raw.example.org/docs/{page}.md"
    new_suite = {
        "upstream": [], "include": [], "context7": None, "synced": None,
        "markdown": template, "manual": True,
    }  # fmt: skip

    async with mcp_client(suite) as c:
        await c.ok(
            "docs", action="write", suite=SUITE, path="README.index.md", fields={"suite": new_suite}
        )

        res = await c.ok("docs", action="status", suite=SUITE)

    assert res["manifest_valid"] is True
    assert res["markdown"] == template and res["manual"] is True


@pytest.mark.parametrize(
    "extra",
    [
        {"markdown": "https://raw.example.org/docs/index.md"},
        {"markdown": "ftp://raw.example.org/{path}"},
        {"markdown": "https://raw.example.org/{path}?v={version}"},
        {"manual": "yes"},
        {"mirror": "https://x.org/"},
    ],
)
async def test_docs_write_refuses_bad_optional_suite_keys(suite: Path, extra: dict) -> None:
    bad = {"upstream": [], "include": [], "context7": None, "synced": None, **extra}

    async with mcp_client(suite) as c:
        err = await c.error(
            "docs", action="write", suite=SUITE, path="README.index.md", fields={"suite": bad}
        )

    assert err.startswith("invalid_schema:")


async def test_docs_status_marks_a_manifest_with_a_bad_template_invalid(suite: Path) -> None:
    manifest = suite / SUITE / "README.index.md"
    manifest.write_text(
        MANIFEST.replace("  synced:", '  markdown: "ftp://x.org/{path}"\n  synced:'),
        encoding="utf-8",
    )

    async with mcp_client(suite) as c:
        res = await c.ok("docs", action="status", suite=SUITE)

    assert res["manifest_valid"] is False


async def test_docs_write_creates_a_local_note_kept_out_of_pages(suite: Path) -> None:
    async with mcp_client(suite) as c:
        await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            path="notas/uso.md",
            body="# Uso propio\n",
            fields={**NEW_FIELDS, "origin": "local"},
        )
        both = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            path="notas/otra.md",
            source=f"{URL}/otra.md",
            body="# Otra\n",
            fields={**NEW_FIELDS, "origin": "local"},
        )
        res = await c.ok("docs", action="status", suite=SUITE, pages=True)

    assert both.startswith("invalid_schema:")
    assert res["local"] == 1 and res["invalid"] == 1 and res["with_source"] == 2
    assert "notas/uso.md" not in res["pages"]


async def test_docs_status_reports_an_invalid_manifest(vault: Path) -> None:
    toml = vault / "episteme.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace('mode = "read-only"', 'mode = "docs"'),
        encoding="utf-8",
    )

    async with mcp_client(vault) as c:
        res = await c.ok("docs", action="status", suite="claude-code")

    assert res["suite"] == "docs/claude-code" and res["manifest_valid"] is False
    assert res["notes"] > 0 and res["invalid"] >= res["notes"] - res["with_source"]


async def test_revise_refuses_a_docs_zone(suite: Path) -> None:
    async with mcp_client(suite) as c:
        text = await c.error("revise", note=f"{SUITE}/{PAGE}", action="append", text="x")

    assert text == f'read_only_zone: {SUITE}/{PAGE} is in a docs zone. Use docs(action="write").'


@pytest.mark.parametrize(("changed", "trail"), [(True, {"docs/mise/a.md": "written"}), (False, {})])
def test_docs_write_enters_the_trail_but_not_the_write_count(
    monkeypatch: pytest.MonkeyPatch, changed: bool, trail: dict
) -> None:
    from episteme import prompting, server

    monkeypatch.setattr(prompting, "TRAIL", {})
    monkeypatch.setattr(prompting, "WRITES", 0)
    text = json.dumps({"path": "docs/mise/a.md", "created": False, "changed": changed})

    server._track_result("docs", {"suite": "mise", "action": "write"}, text)
    server._track_docs_write("docs", {"action": "write"}, text)

    assert trail == prompting.TRAIL and prompting.WRITES == 0


def test_backup_leaves_docs_zones_out(suite: Path) -> None:
    from episteme import backup
    from episteme.vault import Vault

    members = [rel for rel, _ in backup._members(Vault(suite))]

    assert not any(rel.startswith(SUITE) for rel in members)
    assert any(rel.startswith("memory/") for rel in members)


async def test_docs_write_drops_the_frontmatter_a_page_brings(suite: Path) -> None:
    new = "# Getting started\n\nInstall mise with `curl`.\n"

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body="---\ndescription: From the site.\n---\n\n" + new,
        )

    page = suite / SUITE / PAGE
    assert res["changed"] is True and res["hash"] == _hash(new)
    assert page.read_text(encoding="utf-8").endswith("---\n" + new)
    assert "From the site" not in page.read_text(encoding="utf-8")


# -- body_ref: the body comes from the inbox ----------------------------------------------------


def _inbox_file(vault: Path, body: str, name: str | None = None) -> Path:
    folder = vault / ".index" / "docs-inbox" / SUITE
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{name or _hash(body)}.md"
    file.write_text(body, encoding="utf-8", newline="")
    return file


async def test_docs_write_body_ref_replaces_the_body_and_consumes_the_file(suite: Path) -> None:
    new = "# Getting started\n\nInstall mise with `curl`.\n"
    file = _inbox_file(suite, new)

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body_ref=_hash(new),
        )

    page = suite / SUITE / PAGE
    assert res["changed"] is True and res["hash"] == _hash(new)
    assert page.read_text(encoding="utf-8").endswith("---\n" + new)
    assert str(_fm(page)["updated"]) == TODAY
    assert not file.exists()


async def test_docs_write_body_ref_of_the_current_body_changes_nothing_and_consumes_it(
    suite: Path,
) -> None:
    file = _inbox_file(suite, BODY)

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body_ref=_hash(BODY),
        )

    assert res["changed"] is False
    assert not file.exists()


async def test_docs_write_body_ref_creates_a_note(suite: Path) -> None:
    file = _inbox_file(suite, "# Tasks\n")

    async with mcp_client(suite) as c:
        res = await c.ok(
            "docs",
            action="write",
            suite=SUITE,
            path="tasks/running.md",
            source=f"{URL}/tasks/running.md",
            body_ref=_hash("# Tasks\n"),
            fields=NEW_FIELDS,
        )

    note = suite / SUITE / "tasks/running.md"
    assert res["created"] is True
    assert note.read_text(encoding="utf-8").endswith("---\n# Tasks\n")
    assert not file.exists()


async def test_docs_write_refuses_body_together_with_body_ref(suite: Path) -> None:
    file = _inbox_file(suite, "# X\n")

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md",
            body="# X\n", body_ref=_hash("# X\n"),
        )  # fmt: skip

    assert text.startswith("invalid_argument:"), text
    assert file.exists()


@pytest.mark.parametrize("ref", ["../x", "ABCDEF0123456789", "abc", "0123456789abcdef0", ""])
async def test_docs_write_refuses_a_malformed_body_ref(suite: Path, ref: str) -> None:
    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md", body_ref=ref
        )

    assert text.startswith("invalid_argument:"), text


async def test_docs_write_body_ref_without_a_file_is_not_found(suite: Path) -> None:
    async with mcp_client(suite) as c:
        text = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body_ref="0" * 16,
        )

    assert text.startswith("not_found:") and "docs_check.py diff" in text, text
    assert str(suite) not in text


async def test_docs_write_body_ref_whose_content_differs_keeps_the_file(suite: Path) -> None:
    file = _inbox_file(suite, "# Other\n", name="1" * 16)

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body_ref="1" * 16,
        )

    assert text.startswith("invalid_argument:"), text
    assert str(suite) not in text
    assert file.exists()


async def test_docs_write_refuses_a_body_ref_file_over_the_note_limit(suite: Path) -> None:
    big = "# Big\n\n" + "x" * NOTE_MAX_BYTES
    file = _inbox_file(suite, big)

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs",
            action="write",
            suite=SUITE,
            source=f"{URL}/getting-started.md",
            body_ref=_hash(big),
        )

    assert text.startswith("invalid_argument:"), text
    assert file.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
async def test_docs_write_refuses_an_inbox_symlink_that_leaves_the_inbox(
    suite: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("# Out\n", encoding="utf-8")
    folder = suite / ".index" / "docs-inbox" / SUITE
    folder.mkdir(parents=True)
    (folder / f"{_hash('# Out\n')}.md").symlink_to(outside)

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, source=f"{URL}/getting-started.md",
            body_ref=_hash("# Out\n"),
        )  # fmt: skip

    assert text.startswith("outside_vault:"), text
    assert outside.exists()


async def test_docs_write_invalid_schema_keeps_the_body_ref_file(suite: Path) -> None:
    file = _inbox_file(suite, "# X\n")

    async with mcp_client(suite) as c:
        text = await c.error(
            "docs", action="write", suite=SUITE, path="x.md", source=f"{URL}/x.md",
            body_ref=_hash("# X\n"), fields={"title": "X"},
        )  # fmt: skip

    assert text.startswith("invalid_schema:"), text
    assert file.exists()


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({"action": "nope"}, 'invalid_argument: unknown action "nope"'),
        ({"action": "status", "body": "x"}, "body does not apply to action"),
        ({"action": "status", "path": "a.md", "source": "u"}, "path, source does not apply"),
        ({"action": "write", "pages": True, "suite": SUITE}, "pages does not apply"),
        ({"action": "write"}, 'action="write" needs suite'),
    ],
)
async def test_docs_refuses_arguments_that_do_not_fit_the_action(
    suite: Path, args: dict, needle: str
) -> None:
    async with mcp_client(suite) as c:
        text = await c.error("docs", **args)

    assert needle in text


# -- action="remove": a whole suite goes to the trash --------------------------------------------

TRASH = ".index/trash/docs-mise-2026-10-19"


def _engine(vault: Path, monkeypatch: pytest.MonkeyPatch):
    from episteme.engine import Engine

    monkeypatch.setenv("EPISTEME_TODAY", TODAY)
    return Engine(vault, "fabrik")


def _remove(engine, suite: str = SUITE) -> dict:
    from episteme import docs

    with engine.session():
        return docs.docs_remove(engine, suite)


def _error(engine, suite: str) -> str:
    from episteme.errors import EpistemeError

    with pytest.raises(EpistemeError) as exc:
        _remove(engine, suite)
    return str(exc.value)


async def test_docs_remove_moves_the_suite_to_the_trash_and_status_forgets_it(
    suite: Path,
) -> None:
    async with mcp_client(suite) as c:
        res = await c.ok("docs", action="remove", suite="mise")
        status = await c.ok("docs", action="status")
        found = await c.ok("search", query="Getting started")

    assert res == {"suite": SUITE, "removed": True, "trash": TRASH, "notes": 3}
    assert not (suite / SUITE).exists()
    assert (suite / TRASH / PAGE).is_file() and (suite / TRASH / "README.index.md").is_file()
    assert status == {"suites": []}
    assert SUITE not in json.dumps(found)


def test_docs_remove_drops_only_its_zone_and_keeps_the_file_mode(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = suite / "episteme.toml"
    config.chmod(0o600)
    original = (Path(__file__).parent / "fixtures/vault/episteme.toml").read_text(encoding="utf-8")
    engine = _engine(suite, monkeypatch)

    _remove(engine)

    assert config.read_text(encoding="utf-8").rstrip() == original.rstrip()
    assert sys.platform == "win32" or config.stat().st_mode & 0o777 == 0o600
    assert SUITE not in [z.path for z in engine.vault.config.zones]


def test_docs_remove_deletes_the_inbox_and_the_notes_leave_the_index(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = _inbox_file(suite, "# X\n").parent
    engine = _engine(suite, monkeypatch)

    _remove(engine)

    assert not inbox.exists()
    with engine.session():
        rows = engine.index.conn.execute("select path from notes where zone = ?", (SUITE,))
        assert rows.fetchall() == []


def test_docs_remove_a_second_time_is_not_found(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(suite, monkeypatch)
    _remove(engine)

    assert _error(engine, SUITE).startswith(f'not_found: no docs zone "{SUITE}"')


def test_docs_remove_adds_a_number_when_the_trash_name_is_taken(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (suite / TRASH).mkdir(parents=True)
    (suite / f"{TRASH}-2").mkdir()
    engine = _engine(suite, monkeypatch)

    res = _remove(engine)

    assert res["trash"] == f"{TRASH}-3"
    assert (suite / f"{TRASH}-3" / PAGE).is_file()


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("memory", "read_only_zone"),
        ("docs/claude-code", "read_only_zone"),
        ("plans", "read_only_zone"),
        ("nope", "not_found"),
    ],
)
def test_docs_remove_refuses_zones_that_are_not_docs(
    suite: Path, monkeypatch: pytest.MonkeyPatch, name: str, code: str
) -> None:
    before = (suite / "episteme.toml").read_text(encoding="utf-8")
    engine = _engine(suite, monkeypatch)

    assert _error(engine, name).startswith(f"{code}:")
    assert (suite / "episteme.toml").read_text(encoding="utf-8") == before


def test_docs_remove_refuses_a_suite_that_holds_another_zone(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (suite / "episteme.toml").open("a", encoding="utf-8") as fh:
        fh.write('\n[zones."docs/mise/inner"]\nmode = "read-write"\n')
    engine = _engine(suite, monkeypatch)

    assert _error(engine, SUITE).startswith("invalid_argument:")
    assert (suite / SUITE / PAGE).is_file()


def test_docs_remove_moves_the_folder_back_when_the_zone_write_fails(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(suite, monkeypatch)

    def boom(text: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(engine.vault, "write_zones", boom)

    with pytest.raises(OSError, match="disk full"):
        _remove(engine)

    assert (suite / SUITE / PAGE).is_file()
    assert not (suite / TRASH).exists()
    assert f'"{SUITE}"' in (suite / "episteme.toml").read_text(encoding="utf-8")


def test_another_process_with_the_old_config_survives_the_removal(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from episteme import docs

    first, stale = _engine(suite, monkeypatch), _engine(suite, monkeypatch)
    _remove(first)

    with stale.session():
        status = docs.docs_status(stale, SUITE)
    assert status["notes"] == 0
    assert _error(stale, SUITE).startswith("not_found:")


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({"action": "remove"}, 'action="remove" needs suite'),
        ({"action": "remove", "suite": SUITE, "path": "a.md"}, "path does not apply"),
    ],
)
async def test_docs_remove_refuses_arguments_that_do_not_fit(
    suite: Path, args: dict, needle: str
) -> None:
    async with mcp_client(suite) as c:
        text = await c.error("docs", **args)

    assert needle in text
    assert (suite / SUITE / PAGE).is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_docs_remove_refuses_a_suite_that_is_a_symlink(
    suite: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    (suite / SUITE).rename(outside)
    (suite / SUITE).symlink_to(outside, target_is_directory=True)
    engine = _engine(suite, monkeypatch)

    assert _error(engine, SUITE).startswith("invalid_argument:")
    assert (outside / PAGE).is_file()
    assert f'"{SUITE}"' in (suite / "episteme.toml").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
@pytest.mark.parametrize("inside", [True, False])
def test_docs_remove_refuses_a_suite_under_a_symlinked_folder(
    suite: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, inside: bool
) -> None:
    real = (suite / "elsewhere") if inside else (tmp_path / "outside")
    (suite / "docs").rename(real)
    (suite / "docs").symlink_to(real, target_is_directory=True)
    engine = _engine(suite, monkeypatch)

    assert _error(engine, SUITE).startswith(("invalid_argument:", "outside_vault:"))
    assert (real / "mise" / PAGE).is_file()
    assert f'"{SUITE}"' in (suite / "episteme.toml").read_text(encoding="utf-8")
