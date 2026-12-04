"""vault.py: episteme.toml, zones, confinement and atomic writes (cases 3, 4 and 12)."""

from __future__ import annotations

import ntpath
import os
import sys
from pathlib import Path, PurePosixPath

import pytest
from test_startup import _start

from episteme.errors import EpistemeError, StartupError
from episteme.vault import (
    MEMORY,
    PLAN,
    READ_ONLY,
    READ_WRITE,
    Backup,
    Maintenance,
    Messages,
    Plans,
    Recall,
    Vault,
    Zone,
    is_ignored,
    load_config,
)


def test_load_fixture_config(vault: Path) -> None:
    cfg = load_config(vault)
    assert {(z.path, z.mode) for z in cfg.zones} == {
        ("docs/claude-code", READ_ONLY),
        ("memory", MEMORY),
        ("plans", READ_WRITE),
        ("sesiones", "session"),
        ("planes", PLAN),
    }
    assert cfg.plans == Plans(archive_days=7)


def _append_config(vault: Path, extra: str) -> None:
    toml = vault / "episteme.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "\n" + extra + "\n", encoding="utf-8")


def test_legacy_checkpoint_table_is_ignored(vault: Path) -> None:
    _append_config(vault, '[checkpoint]\nstate_glob = ".fabrik/**/estado.md"')

    cfg = load_config(vault)

    assert not hasattr(cfg, "state_glob")
    assert any(z.path == "memory" for z in cfg.zones)


def test_declared_plan_zone_replaces_the_implicit_one(vault: Path) -> None:
    _append_config(vault, '[zones."copias"]\nmode = "plan"\n[plans]\narchive_days = 3')

    cfg = load_config(vault)

    assert Zone("copias", PLAN) in cfg.zones and not any(z.path == "planes" for z in cfg.zones)
    assert cfg.plans.archive_days == 3


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        ('[zones."planes"]\nmode = "read-write"', 'must have mode "plan"'),
        ("[plans]\narchive_days = 0", "archive_days must be an integer >= 1"),
        ("[plans]\narchive_days = true", "archive_days must be an integer >= 1"),
        ("[plans]\nkeep = 3", 'unknown key "keep"'),
    ],
)
def test_bad_plans_config_stops_startup(vault: Path, extra: str, needle: str) -> None:
    _append_config(vault, extra)

    with pytest.raises(StartupError, match=needle):
        load_config(vault)


def test_recall_groups_default_to_none(vault: Path) -> None:
    assert load_config(vault).recall == Recall()
    assert Recall().groups == ()
    assert Recall().ignore == frozenset()


def test_recall_ignore_loads_normalised_words(vault: Path) -> None:
    _append_config(vault, '[recall]\nignore = ["Revisa", "año"]')

    assert load_config(vault).recall.ignore == frozenset({"revisa", "ano"})


def test_recall_private_loads_when_valid(vault: Path) -> None:
    _append_config(vault, '[recall]\ngroups = [["empresa", "filial"]]\nprivate = ["perfiles"]')

    assert load_config(vault).recall.private == frozenset({"perfiles"})


def test_recall_groups_load_when_valid(vault: Path) -> None:
    _append_config(vault, '[recall]\ngroups = [["empresa", "filial"], ["a", "b", "c"]]')

    cfg = load_config(vault)

    assert cfg.recall.groups == (("empresa", "filial"), ("a", "b", "c"))


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        ('[recall]\ngroups = "empresa"', "groups must be a list of lists"),
        ('[recall]\ngroups = ["empresa", "filial"]', "groups must be a list of lists"),
        ('[recall]\ngroups = [["empresa"]]', "at least 2 projects"),
        ('[recall]\ngroups = [["empresa", ""]]', "non-empty text"),
        ('[recall]\ngroups = [["empresa", 3]]', "non-empty text"),
        ('[recall]\ngroups = [["empresa", "_shared"]]', '"_shared" is always included'),
        ('[recall]\nmax = 3', 'unknown key "max"'),
        ('[recall]\nignore = "user"', "ignore must be a list of words"),
        ('[recall]\nignore = ["wp-connector"]', "one word"),
        ('[recall]\nignore = [""]', "one word"),
        ('[recall]\nignore = [3]', "one word"),
        ('[recall]\nprivate = "perfiles"', "private must be a list of projects"),
        ('[recall]\nprivate = ["perfiles", ""]', "private must be a list of projects"),
        (
            '[recall]\ngroups = [["empresa", "perfiles"]]\nprivate = ["perfiles"]',
            '"perfiles" is in private',
        ),
    ],
)
def test_bad_recall_config_stops_startup(vault: Path, extra: str, needle: str) -> None:
    _append_config(vault, extra)

    with pytest.raises(StartupError, match=needle):
        load_config(vault)


def test_messages_default_to_disabled(vault: Path) -> None:
    cfg = load_config(vault)

    assert cfg.messages == Messages()
    assert not cfg.messages.enabled
    assert cfg.messages.expire_hours == 24
    assert cfg.messages.agy_wait_seconds == 0


def test_messages_load_when_valid(vault: Path) -> None:
    _append_config(
        vault,
        '[messages]\nenabled = true\nprojects = ["episteme"]\nisolated = ["claude-work"]\n'
        "expire_hours = 6\nagy_wait_seconds = 840",
    )

    cfg = load_config(vault)

    assert cfg.messages == Messages(True, ("episteme",), ("claude-work",), 6, 840)


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        ('enabled = "yes"', "enabled must be true or false"),
        ('projects = "episteme"', "projects must be a list"),
        ('isolated = ["claude-work", ""]', "isolated must be a list"),
        ("expire_hours = 0", "expire_hours must be an integer >= 1"),
        ("expire_hours = true", "expire_hours must be an integer >= 1"),
        ("agy_wait_seconds = -1", "agy_wait_seconds must be an integer >= 0"),
        ("agy_wait_seconds = 841", "agy_wait_seconds must be at most 840"),
        ("wait = 3", 'unknown key "wait"'),
    ],
)
def test_bad_messages_config_stops_startup(vault: Path, extra: str, needle: str) -> None:
    _append_config(vault, "[messages]\n" + extra)

    with pytest.raises(StartupError, match=needle):
        load_config(vault)


@pytest.mark.parametrize(
    "toml",
    [
        '[zones."docs"]\nmode = "write"\n',
        '[zones."docs"]\nmode = "read-only"\n[zones."docs/"]\nmode = "memory"\n',
        '[zones."docs"]\nmode = "read-only"\n[zones."docs"]\nmode = "memory"\n',
        "not toml at all [",
    ],
)
def test_bad_config_refuses_to_start(tmp_path: Path, toml: str) -> None:
    (tmp_path / "episteme.toml").write_text(toml)
    with pytest.raises(StartupError):
        load_config(tmp_path)
    proc = _start("--vault", str(tmp_path))
    assert proc.returncode != 0
    assert proc.stderr
    assert not (tmp_path / ".index").exists()


def test_maintenance_backup_defaults(vault: Path) -> None:
    cfg = load_config(vault)
    assert cfg.maintenance == Maintenance(every_days=1, notify=True, archive_expired=False)
    assert cfg.backup == Backup(dir=None, keep=14)


def test_maintenance_backup_valid(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    target = tmp_path / "backups"
    (vault_dir / "episteme.toml").write_text(
        "[maintenance]\nevery_days = 7\nnotify = false\narchive_expired = true\n"
        f"[backup]\ndir = '{target}'\nkeep = 3\n",
        encoding="utf-8",
    )
    cfg = load_config(vault_dir)
    assert cfg.maintenance == Maintenance(every_days=7, notify=False, archive_expired=True)
    assert cfg.backup == Backup(dir=target, keep=3)


@pytest.mark.parametrize(
    "toml",
    [
        "[maintenance]\nevery_dayz = 1\n",
        "[backup]\ndir = '{abs}'\nretain = 2\n",
        "maintenance = 3\n",
        "[maintenance]\nevery_days = 0\n",
        "[maintenance]\nevery_days = true\n",
        '[maintenance]\nnotify = "yes"\n',
        "[maintenance]\narchive_expired = 1\n",
        "[backup]\nkeep = 3\n",
        "[backup]\ndir = '{abs}'\nkeep = true\n",
        "[backup]\ndir = '{abs}'\nkeep = 0\n",
        "[backup]\ndir = ''\n",
        "[backup]\ndir = 'relative/backups'\n",
        "[backup]\ndir = '{vault}'\n",
        "[backup]\ndir = '{vault}/sub/backups'\n",
    ],
)
def test_bad_maintenance_backup_refuses_to_start(tmp_path: Path, toml: str) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    toml = toml.replace("{abs}", str(tmp_path / "out")).replace("{vault}", str(vault_dir))
    (vault_dir / "episteme.toml").write_text(toml, encoding="utf-8")
    with pytest.raises(StartupError):
        load_config(vault_dir)
    proc = _start("--vault", str(vault_dir))
    assert proc.returncode != 0
    assert proc.stderr
    assert not (vault_dir / ".index").exists()


def test_zone_lookup_prefers_most_specific(tmp_path: Path) -> None:
    (tmp_path / "episteme.toml").write_text(
        '[zones."docs"]\nmode = "read-write"\n[zones."docs/claude-code"]\nmode = "read-only"\n'
    )
    v = Vault(tmp_path)
    assert v.mode_for("docs/claude-code/x.md") == READ_ONLY
    assert v.mode_for("docs/other.md") == READ_WRITE
    assert v.mode_for("docs-other/x.md") == READ_ONLY
    assert v.mode_for("scratch/x.md") == READ_ONLY


def test_read_only_zone_rejected(vault: Path) -> None:
    v = Vault(vault)
    with pytest.raises(EpistemeError) as err:
        v.check_writable("docs/claude-code/hooks-reference.md")
    assert err.value.code == "read_only_zone"
    with pytest.raises(EpistemeError) as err:
        v.check_writable("scratch/x.md")
    assert err.value.code == "read_only_zone"
    assert v.check_writable("plans/x.md") == READ_WRITE
    assert v.check_writable("memory/fabrik/x.md") == MEMORY


@pytest.mark.parametrize("bad", ["../x.md", "docs/../../x.md", "/etc/passwd", "~/x.md"])
def test_confinement(vault: Path, bad: str) -> None:
    with pytest.raises(EpistemeError) as err:
        Vault(vault).resolve(bad)
    assert err.value.code == "outside_vault"


def test_symlink_leaving_vault(vault: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("# secret\n")
    os.symlink(outside, vault / "plans")
    v = Vault(vault)
    with pytest.raises(EpistemeError) as err:
        v.resolve("plans/secret.md")
    assert err.value.code == "outside_vault"
    with pytest.raises(EpistemeError):
        v.write_atomic("plans/new.md", "x")
    assert not (outside / "new.md").exists()
    assert "plans/secret.md" not in {rel for rel, _ in v.iter_notes()}


def test_symlink_into_read_only_zone_is_read_only(vault: Path) -> None:
    target = "docs/claude-code/hooks-reference.md"
    (vault / "plans").mkdir()
    os.symlink(vault / target, vault / "plans/link.md")
    with pytest.raises(EpistemeError) as err:
        Vault(vault).check_writable("plans/link.md")
    assert err.value.code == "read_only_zone"
    assert target in str(err.value)


def test_temporary_files_are_never_notes(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    real_replace, real_link = os.replace, os.link

    def replace(src: str, dst: str) -> None:
        seen.append(str(src))
        real_replace(src, dst)

    def link(src: str, dst: str) -> None:
        seen.append(str(src))
        real_link(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "link", link)
    v = Vault(vault)
    v.write_atomic("plans/a.md", "one\n")
    v.create_exclusive("plans/b.md", "two\n")
    assert len(seen) == 2
    assert all(is_ignored(PurePosixPath(name).name) for name in seen)


def test_atomic_write_retries_while_windows_holds_the_note_open(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real_replace = os.replace

    def replace(src: str, dst: str) -> None:
        calls.append(str(src))
        if len(calls) <= 2:
            raise PermissionError(13, "Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "replace", replace)

    Vault(vault).write_atomic("plans/a.md", "two\n")

    assert (vault / "plans" / "a.md").read_text(encoding="utf-8") == "two\n"
    assert len(calls) == 3
    assert not [p for p in (vault / "plans").iterdir() if ".tmp-" in p.name]


def test_atomic_write_raises_permission_error_at_once_outside_windows(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def replace(src: str, dst: str) -> None:
        calls.append(str(src))
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "replace", replace)

    with pytest.raises(PermissionError):
        Vault(vault).write_atomic("plans/a.md", "two\n")

    assert len(calls) == 1
    assert not [p for p in (vault / "plans").iterdir() if ".tmp-" in p.name]


def test_atomic_write_and_exclusive_create(vault: Path) -> None:
    v = Vault(vault)
    v.write_atomic("plans/a.md", "one\n")
    v.write_atomic("plans/a.md", "two\n")
    assert (vault / "plans/a.md").read_text() == "two\n"
    assert v.create_exclusive("plans/b.md", "b\n")
    assert not v.create_exclusive("plans/b.md", "other\n")
    assert (vault / "plans/b.md").read_text() == "b\n"
    assert not [p for p in (vault / "plans").iterdir() if p.name.startswith(".tmp-")]


def test_iter_notes_skips_hidden_and_non_markdown(vault: Path) -> None:
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "x.md").write_text("x")
    notes = {rel for rel, _ in Vault(vault).iter_notes()}
    assert "docs/claude-code/hooks-reference.md" in notes
    assert "docs/llms.txt" not in notes
    assert not any(n.startswith(".") for n in notes)
    assert is_ignored(".git/x.md") and is_ignored("docs/llms.txt")


def test_resolve_wraps_os_errors(vault: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v = Vault(vault)
    with pytest.raises(EpistemeError) as err:
        v.resolve("memory/a\x00b.md")
    assert err.value.code == "invalid_argument" and str(vault) not in str(err.value)

    def boom(_path: object) -> str:
        raise OSError("File name too long")

    monkeypatch.setattr(os.path, "realpath", boom)
    with pytest.raises(EpistemeError) as err:
        v.resolve("memory/" + "a" * 300 + ".md")
    assert err.value.code == "invalid_argument" and str(vault) not in str(err.value)


WINDOWS_REFUSED = [
    "memory/CON",
    "memory/con.md",
    "memory/Lpt1.txt",
    "memory/com9 .md",
    "NUL/x.md",
    "memory/aux.tar.gz",
    "memory/a:b.md",
    "memory/x.md:stream",
    "memory/x.",
    "memory/x ",
]
WINDOWS_FINE = ["memory/console.md", "memory/com10.md", "memory/nullish/x.md", "memory/a.b.md"]


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("bad", WINDOWS_REFUSED)
def test_resolve_refuses_names_windows_cannot_hold(
    vault: Path, monkeypatch: pytest.MonkeyPatch, bad: str, windows: bool
) -> None:
    v = Vault(vault)
    if windows:
        monkeypatch.setattr(os, "path", ntpath)

    with pytest.raises(EpistemeError) as err:
        v.resolve(bad)

    assert err.value.code == "invalid_argument"


@pytest.mark.parametrize("name", WINDOWS_FINE)
def test_resolve_accepts_names_close_to_reserved_ones(vault: Path, name: str) -> None:
    v = Vault(vault)

    assert v.resolve(name) == v.root / name


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize(
    "key", ["a\\\\..\\\\b", "docs/CON", "docs/x:y", "docs/aux.md", "docs/x.", "Lpt3"]
)
def test_zone_with_a_name_windows_cannot_hold_stops_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, windows: bool
) -> None:
    (tmp_path / "episteme.toml").write_text(f'[zones."{key}"]\nmode = "read-only"\n')
    if windows:
        monkeypatch.setattr(os, "path", ntpath)

    with pytest.raises(StartupError):
        load_config(tmp_path)


def test_zone_key_with_backslashes_is_normalised(tmp_path: Path) -> None:
    (tmp_path / "episteme.toml").write_text('[zones."docs\\\\suite"]\nmode = "read-only"\n')

    assert "docs/suite" in {z.path for z in load_config(tmp_path).zones}


@pytest.mark.parametrize("name", ["CON", "nul", "Com1", "lpt9.notes", "aux.md"])
def test_project_names_and_plan_slugs_refuse_windows_device_names(name: str) -> None:
    from episteme.memory.schema import _PROJECT_NAME
    from episteme.plans import SLUG

    assert not _PROJECT_NAME.fullmatch(name)
    assert not SLUG.fullmatch(name)


def test_project_names_refuse_a_final_dot_and_keep_the_usual_ones() -> None:
    from episteme.memory.schema import _PROJECT_NAME
    from episteme.plans import SLUG

    assert not _PROJECT_NAME.fullmatch("episteme.")
    assert all(_PROJECT_NAME.fullmatch(n) for n in ("episteme", "_shared", "console", "com10"))
    assert all(SLUG.fullmatch(n) for n in ("goofy-plan", "con-plan", "lpt10", "nullable"))
