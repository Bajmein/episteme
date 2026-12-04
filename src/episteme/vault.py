"""episteme.toml, zones, path confinement and atomic writes."""

from __future__ import annotations

import datetime as dt
import os
import stat
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import IO

import tomlkit

from episteme.errors import (
    NOT_FOUND,
    OUTSIDE_VAULT,
    READ_ONLY_ZONE,
    EpistemeError,
    StartupError,
    invalid,
)
from episteme.markdown import tokens
from episteme.names import WINDOWS_NAMES_HINT, is_reserved_windows_name
from episteme.perms import FILE_MODE, make_private_dir

READ_ONLY = "read-only"
READ_WRITE = "read-write"
MEMORY = "memory"
DOCS = "docs"
SESSION = "session"
PLAN = "plan"
MODES = (READ_ONLY, READ_WRITE, MEMORY, DOCS, SESSION, PLAN)
# Zones that only their own tool writes: mode -> that tool. revise refuses them.
TOOL_MODES: dict[str, str] = {DOCS: 'docs(action="write")', SESSION: "session", PLAN: "plan"}
# The session and plan zones load_config adds when episteme.toml declares none.
SESSION_ZONE = "sesiones"
PLAN_ZONE = "planes"
CONFIG_FILE = "episteme.toml"
INDEX_DIR = ".index"
DEFAULT_EVERY_DAYS = 1
DEFAULT_BACKUP_KEEP = 14
DEFAULT_ARCHIVE_DAYS = 7
DEFAULT_NUDGE_EVERY = 0  # 0: the "state not saved in N messages" nudge is off
SESSION_KEYS = (
    "extract",
    "compact_state",
    "archive_days",
    "nudge_every",
)
PLAN_KEYS = ("archive_days",)
RECALL_KEYS = ("groups", "ignore", "private")
MESSAGES_KEYS = ("enabled", "projects", "isolated", "expire_hours", "agy_wait_seconds")
DEFAULT_EXPIRE_HOURS = 24
DEFAULT_AGY_WAIT_SECONDS = 0  # opt-in: while agy's Stop waits, the person's prompts queue
MAX_AGY_WAIT_SECONDS = 840  # the agy Stop hook times out at 900 s


@dataclass
class DirListing:
    """A cached directory listing: visible subdirectories and ``.md`` notes (relative paths)."""

    mtime_ns: int
    subdirs: list[str]
    notes: list[str]


@dataclass(frozen=True)
class Zone:
    path: str
    mode: str


@dataclass(frozen=True)
class Maintenance:
    every_days: int = DEFAULT_EVERY_DAYS
    notify: bool = True
    archive_expired: bool = False


@dataclass(frozen=True)
class Backup:
    dir: Path | None = None
    keep: int = DEFAULT_BACKUP_KEEP


@dataclass(frozen=True)
class Session:
    extract: bool = True
    compact_state: bool = True
    archive_days: int = DEFAULT_ARCHIVE_DAYS
    nudge_every: int = DEFAULT_NUDGE_EVERY


@dataclass(frozen=True)
class Plans:
    archive_days: int = DEFAULT_ARCHIVE_DAYS


@dataclass(frozen=True)
class Recall:
    groups: tuple[tuple[str, ...], ...] = ()
    ignore: frozenset[str] = frozenset()
    private: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Messages:
    """``[messages]``: opt-in messaging between agent sessions (disabled by default)."""

    enabled: bool = False
    projects: tuple[str, ...] = ()
    isolated: tuple[str, ...] = ()
    expire_hours: int = DEFAULT_EXPIRE_HOURS
    agy_wait_seconds: int = DEFAULT_AGY_WAIT_SECONDS


@dataclass
class Config:
    zones: list[Zone] = field(default_factory=list)
    maintenance: Maintenance = field(default_factory=Maintenance)
    backup: Backup = field(default_factory=Backup)
    session: Session = field(default_factory=Session)
    plans: Plans = field(default_factory=Plans)
    recall: Recall = field(default_factory=Recall)
    messages: Messages = field(default_factory=Messages)


def _table(data: dict, name: str, allowed: tuple[str, ...]) -> dict:
    """Return ``[name]`` from the TOML data, rejecting non-tables and unknown keys."""
    table = data.get(name, {})
    if not isinstance(table, dict):
        raise StartupError(f"[{name}] in episteme.toml must be a table.")
    for key in table:
        if key not in allowed:
            raise StartupError(
                f'[{name}] has unknown key "{key}"; valid keys are {", ".join(allowed)}.'
            )
    return table


def _is_positive_int(value: object) -> bool:
    """True for an int >= 1; ``bool`` is excluded."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _is_non_negative_int(value: object) -> bool:
    """True for an int >= 0; ``bool`` is excluded."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _int_min1(table: dict, name: str, key: str, default: int) -> int:
    value = table.get(key, default)
    if not _is_positive_int(value):
        raise StartupError(f"[{name}] {key} must be an integer >= 1.")
    return value


def _int_min0(table: dict, name: str, key: str, default: int) -> int:
    value = table.get(key, default)
    if not _is_non_negative_int(value):
        raise StartupError(f"[{name}] {key} must be an integer >= 0.")
    return value


def _flag(table: dict, name: str, key: str, default: bool) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise StartupError(f"[{name}] {key} must be true or false.")
    return value


def _load_maintenance(data: dict) -> Maintenance:
    table = _table(data, "maintenance", ("every_days", "notify", "archive_expired"))
    return Maintenance(
        every_days=_int_min1(table, "maintenance", "every_days", DEFAULT_EVERY_DAYS),
        notify=_flag(table, "maintenance", "notify", True),
        archive_expired=_flag(table, "maintenance", "archive_expired", False),
    )


def _load_session(data: dict) -> Session:
    table = _table(data, "session", SESSION_KEYS)
    return Session(
        extract=_flag(table, "session", "extract", True),
        compact_state=_flag(table, "session", "compact_state", True),
        archive_days=_int_min1(table, "session", "archive_days", DEFAULT_ARCHIVE_DAYS),
        nudge_every=_int_min0(table, "session", "nudge_every", DEFAULT_NUDGE_EVERY),
    )


def _load_plans(data: dict) -> Plans:
    table = _table(data, "plans", PLAN_KEYS)
    return Plans(archive_days=_int_min1(table, "plans", "archive_days", DEFAULT_ARCHIVE_DAYS))


def _is_name(value: object) -> bool:
    """True for a non-empty text."""
    return isinstance(value, str) and bool(value)


def _recall_group(group: object) -> tuple[str, ...]:
    """One ``[recall] groups`` entry as a tuple of project names, or raise StartupError."""
    if not isinstance(group, list):
        raise StartupError("[recall] groups must be a list of lists of projects.")
    if len(group) < 2:
        raise StartupError("[recall] groups: each group needs at least 2 projects.")
    return _group_names(group)


def _recall_ignore(value: object) -> frozenset[str]:
    """``[recall] ignore`` as normalised words (``markdown.tokens``), or raise StartupError."""
    if not isinstance(value, list):
        raise StartupError("[recall] ignore must be a list of words.")
    words: set[str] = set()
    for item in value:
        found = tokens(item) if isinstance(item, str) else []
        if len(found) != 1:
            raise StartupError(f'[recall] ignore: each entry must be one word ("{item}").')
        words.add(found[0])
    return frozenset(words)


def _group_names(group: list) -> tuple[str, ...]:
    """The project names of a group: non-empty texts, without ``_shared``."""
    if not all(map(_is_name, group)):
        raise StartupError("[recall] groups: each project must be a non-empty text.")
    if "_shared" in group:
        raise StartupError('[recall] groups: "_shared" is always included; remove it.')
    return tuple(group)


def _recall_private(value: object) -> frozenset[str]:
    """``[recall] private``: projects no group may contain, or raise StartupError."""
    if not isinstance(value, list) or not all(map(_is_name, value)):
        raise StartupError("[recall] private must be a list of projects.")
    return frozenset(value)


def _load_recall(data: dict) -> Recall:
    table = _table(data, "recall", RECALL_KEYS)
    groups = table.get("groups", [])
    if not isinstance(groups, list):
        raise StartupError("[recall] groups must be a list of lists of projects.")
    parsed = tuple(_recall_group(g) for g in groups)
    private = _recall_private(table.get("private", []))
    clash = next((p for group in parsed for p in group if p in private), None)
    if clash is not None:
        raise StartupError(
            f'[recall] groups: "{clash}" is in private; remove it from the group or from private.'
        )
    return Recall(
        groups=parsed,
        ignore=_recall_ignore(table.get("ignore", [])),
        private=private,
    )


def _parse_recall(text: str) -> Recall:
    """``[recall]`` of the episteme.toml ``text``; a bad table is ``invalid_argument``."""
    try:
        return _load_recall(tomllib.loads(text))
    except (StartupError, tomllib.TOMLDecodeError) as exc:
        raise invalid(f"{exc} Change the groups or fix episteme.toml and try again.") from exc


def _names(table: dict, key: str) -> tuple[str, ...]:
    """``[messages] <key>`` as a tuple of non-empty texts, or raise StartupError."""
    value = table.get(key, [])
    if not isinstance(value, list) or not all(map(_is_name, value)):
        raise StartupError(f"[messages] {key} must be a list of non-empty texts.")
    return tuple(value)


def _load_messages(data: dict) -> Messages:
    table = _table(data, "messages", MESSAGES_KEYS)
    wait = _int_min0(table, "messages", "agy_wait_seconds", DEFAULT_AGY_WAIT_SECONDS)
    if wait > MAX_AGY_WAIT_SECONDS:
        raise StartupError(f"[messages] agy_wait_seconds must be at most {MAX_AGY_WAIT_SECONDS}.")
    return Messages(
        enabled=_flag(table, "messages", "enabled", False),
        projects=_names(table, "projects"),
        isolated=_names(table, "isolated"),
        expire_hours=_int_min1(table, "messages", "expire_hours", DEFAULT_EXPIRE_HOURS),
        agy_wait_seconds=wait,
    )


def _with_recall_groups(text: str, groups: list[list[str]]) -> str:
    """``text`` (episteme.toml) with ``[recall] groups`` set; no groups drops the key."""
    doc = tomlkit.parse(text)
    recall = doc.get("recall")
    if recall is None:
        if not groups:
            return text
        recall = doc["recall"] = tomlkit.table()
    if groups:
        recall["groups"] = groups
    elif "groups" in recall:
        del recall["groups"]
    return tomlkit.dumps(doc)


def _without_zone(text: str, name: str) -> str | None:
    """``text`` (episteme.toml) without the table of zone ``name``; None if it is not there."""
    doc = tomlkit.parse(text)
    zones = doc.get("zones") or {}
    key = next((k for k in zones if _zone_name(k) == name), None)
    if key is None:
        return None
    del zones[key]
    return tomlkit.dumps(doc)


def _backup_dir(raw: str) -> Path:
    """Expand ``raw`` into an absolute backup directory or raise StartupError."""
    try:
        target = Path(raw).expanduser()
    except RuntimeError as exc:
        raise StartupError(f'[backup] dir "{raw}" cannot be expanded: {exc}.') from exc
    if not target.is_absolute():
        raise StartupError(f'[backup] dir "{raw}" must be an absolute path.')
    return target


def _check_outside_vault(target: Path, raw: str, root: Path) -> None:
    """Raise StartupError when ``target`` is the vault or lies inside it."""
    real = Path(os.path.normcase(os.path.realpath(target)))
    real_root = Path(os.path.normcase(os.path.realpath(root)))
    if real == real_root or real_root in real.parents:
        raise StartupError(f'[backup] dir "{raw}" must be outside the vault.')


def _load_backup(data: dict, root: Path) -> Backup:
    table = _table(data, "backup", ("dir", "keep"))
    if "backup" not in data:
        return Backup()
    raw = table.get("dir")
    if not isinstance(raw, str) or not raw.strip():
        raise StartupError("[backup] dir must be a non-empty string.")
    target = _backup_dir(raw)
    _check_outside_vault(target, raw, root)
    return Backup(dir=target, keep=_int_min1(table, "backup", "keep", DEFAULT_BACKUP_KEEP))


def _zone_name(key: str) -> str:
    """Normalise a zone key into a vault-relative path or raise StartupError."""
    normal = key.strip().replace("\\", "/")
    name = normal.strip("/")
    parts = PurePosixPath(name).parts
    if not name or ".." in parts or normal.startswith("/"):
        raise StartupError(f'zone "{key}" must be a path relative to the vault root.')
    if any(is_reserved_windows_name(p) for p in parts):
        raise StartupError(f'zone "{key}" has a name Windows cannot hold. {WINDOWS_NAMES_HINT}')
    return name


def _zone_mode(name: str, value: object) -> str:
    """The valid ``mode`` of a zone table or raise StartupError."""
    mode = value.get("mode") if isinstance(value, dict) else None
    if mode not in MODES:
        raise StartupError(f'zone "{name}" has mode {mode!r}; use one of {", ".join(MODES)}.')
    return mode


def _load_zones(data: dict) -> list[Zone]:
    zones: list[Zone] = []
    seen: set[str] = set()
    raw_zones = data.get("zones", {})
    if not isinstance(raw_zones, dict):
        raise StartupError("[zones] in episteme.toml must be a table of zone paths.")
    for key, value in raw_zones.items():
        name = _zone_name(key)
        if name in seen:
            raise StartupError(f'zone "{name}" is declared twice in episteme.toml.')
        seen.add(name)
        zones.append(Zone(name, _zone_mode(name, value)))
    zones = _with_implicit_zone(
        zones, Zone(SESSION_ZONE, SESSION), "the session state lives there"
    )
    return _with_implicit_zone(zones, Zone(PLAN_ZONE, PLAN), "the plan copies live there")


def _with_implicit_zone(zones: list[Zone], implicit: Zone, what: str) -> list[Zone]:
    """``zones`` plus ``implicit`` when no zone has its mode (``sesiones``, ``planes``)."""
    if any(z.mode == implicit.mode for z in zones):
        return zones
    if any(z.path == implicit.path for z in zones):
        raise StartupError(
            f'zone "{implicit.path}" must have mode "{implicit.mode}" ({what}). '
            f'Set its mode to "{implicit.mode}" or declare another zone with that mode.'
        )
    return [*zones, implicit]


def load_config(root: Path) -> Config:
    """Parse ``episteme.toml``; any invalid value raises StartupError."""
    path = root / CONFIG_FILE
    if path.is_symlink():
        raise StartupError(f"{CONFIG_FILE} must be a regular file, not a symlink. Replace it.")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise StartupError(f"cannot read {path}: {exc}. Fix the file and restart.") from exc
    return Config(
        _load_zones(data),
        _load_maintenance(data),
        _load_backup(data, root),
        _load_session(data),
        _load_plans(data),
        _load_recall(data),
        _load_messages(data),
    )


def today() -> dt.date:
    """Today's local date, or ``EPISTEME_TODAY`` (YYYY-MM-DD) when set."""
    fixed = os.environ.get("EPISTEME_TODAY")
    if fixed:
        return dt.date.fromisoformat(fixed)
    return dt.date.today()


def _is_absolute_like(rel: str, pure: PurePosixPath) -> bool:
    """True for POSIX-absolute, ``~`` home or drive-letter (``C:``) paths."""
    return pure.is_absolute() or rel.startswith("~") or (len(rel) > 1 and rel[1] == ":")


def _relative_parts(rel: str) -> tuple[str, PurePosixPath]:
    """Check a path that arrives from a tool; return it with ``/`` separators, and its parts."""
    if not isinstance(rel, str) or not rel.strip():
        raise invalid("empty path. Pass a path relative to the vault.")
    if "\x00" in rel:
        raise invalid("path has a null character. Use a plain path relative to the vault.")
    rel = rel.replace("\\", "/")
    pure = PurePosixPath(rel)
    if _is_absolute_like(rel, pure):
        raise EpistemeError(
            OUTSIDE_VAULT, f'"{rel}" is absolute. Use a path relative to the vault.'
        )
    if ".." in pure.parts:
        raise EpistemeError(
            OUTSIDE_VAULT, f'"{rel}" leaves the vault. Use a path relative to the vault.'
        )
    _check_windows_names(rel, pure)
    return rel, pure


def _check_windows_names(rel: str, pure: PurePosixPath) -> None:
    """Refuse a path with a part Windows cannot hold; say how to keep an existing note."""
    if any(is_reserved_windows_name(p) for p in pure.parts):
        raise invalid(
            f'"{rel}" has a name Windows cannot hold. {WINDOWS_NAMES_HINT} '
            "An existing note: rename it by hand, outside episteme (for example in Obsidian)."
        )


def _real_path(root: Path, rel: str, pure: PurePosixPath) -> Path:
    """``realpath`` of ``root / pure``; an unusable path is ``invalid_argument``, not a crash."""
    try:
        return Path(os.path.realpath(root / pure))
    except OSError, ValueError:
        raise invalid(f'"{rel}" is not a usable path. Use a shorter plain path.') from None


def is_ignored(rel: str) -> bool:
    """Dot folders (.obsidian, .index, .git…) and non-Markdown files are invisible."""
    parts = PurePosixPath(rel).parts
    return any(p.startswith(".") for p in parts[:-1]) or not rel.lower().endswith(".md")


def _dir_mtime(base: Path) -> int | None:
    """Directory mtime in ns, or None if it cannot be stat-ed."""
    try:
        return base.stat().st_mtime_ns
    except OSError:
        return None


LOCK_WAIT_SECONDS = 30  # Windows only: POSIX flock waits as long as it takes
REPLACE_WAIT_SECONDS = 2  # Windows only: another process reading the note blocks os.replace


def _lock_file(fh: IO[bytes]) -> bool:
    """Lock ``fh`` exclusively (POSIX flock, Windows msvcrt); False if Windows gave up waiting."""
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if time.monotonic() > deadline:
                    return False  # the freshness check in NoteFile.save still applies
                time.sleep(0.05)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return True


def _unlock_file(fh: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _replace(src: str, dst: Path) -> None:
    """``os.replace``, retried on Windows while another process has ``dst`` open."""
    deadline = time.monotonic() + REPLACE_WAIT_SECONDS
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() > deadline:
                raise
            time.sleep(0.05)


class Vault:
    """A vault root with its zones. All paths handed out are relative and use ``/``."""

    def __init__(self, root: Path) -> None:
        self.root = Path(os.path.realpath(root))
        self.config = load_config(self.root)

    # -- paths -------------------------------------------------------------

    def resolve(self, rel: str) -> Path:
        """Turn a vault-relative path into an absolute one, confined to the vault."""
        rel, pure = _relative_parts(rel)
        full = _real_path(self.root, rel, pure)
        if full != self.root and self.root not in full.parents:
            raise EpistemeError(
                OUTSIDE_VAULT,
                f'"{rel}" resolves outside the vault through a symlink. '
                "Use a path inside the vault.",
            )
        return full

    def rel(self, path: Path) -> str:
        return Path(os.path.realpath(path)).relative_to(self.root).as_posix()

    def iter_notes(self) -> Iterator[tuple[str, os.stat_result]]:
        """Every visible ``.md`` note with its stat, skipping symlinks that leave the vault."""
        yield from self.scan_notes({})

    def scan_notes(self, cache: dict[str, DirListing]) -> Iterator[tuple[str, os.stat_result]]:
        """Like ``iter_notes``, reusing a directory's listing while its mtime is unchanged.

        A directory's mtime moves when an entry is added, removed or renamed (also on atomic
        replace), so the listing is only rebuilt then. Files are always stat-ed: an in-place
        edit does not touch the directory. ``cache`` (keyed by relative dir, ``""`` for the root)
        is updated in place and pruned of directories that no longer exist.
        """
        seen: set[str] = set()
        stack = [""]
        while stack:
            reldir = stack.pop()
            base = self.root / reldir if reldir else self.root
            dir_mtime = _dir_mtime(base)
            if dir_mtime is None:
                continue
            seen.add(reldir)
            listing = cache.get(reldir)
            if listing is None or listing.mtime_ns != dir_mtime:
                listing = self._list_dir(base, reldir, dir_mtime)
                cache[reldir] = listing
            stack.extend(reversed(listing.subdirs))
            for rel in listing.notes:
                st = self._stat_note(rel)
                if st is not None:
                    yield rel, st
        for gone in set(cache) - seen:
            del cache[gone]

    def _stat_note(self, rel: str) -> os.stat_result | None:
        """Stat of the note at ``rel``, or None if it vanished."""
        try:
            return (self.root / rel).stat()
        except OSError:
            return None

    def _note_visible(self, rel: str) -> bool:
        """False for a symlinked note that leaves the vault."""
        try:
            self.resolve(rel)
        except EpistemeError:
            return False
        return True

    def _list_dir(self, base: Path, reldir: str, mtime_ns: int) -> DirListing:
        subdirs: list[str] = []
        notes: list[str] = []
        try:
            entries = sorted(os.scandir(base), key=lambda e: e.name)
        except OSError:
            return DirListing(mtime_ns, [], [])
        for entry in entries:
            rel = f"{reldir}/{entry.name}" if reldir else entry.name
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith("."):
                    subdirs.append(rel)
                continue
            if not entry.name.lower().endswith(".md"):
                continue
            if entry.is_symlink() and not self._note_visible(rel):
                continue
            notes.append(rel)
        return DirListing(mtime_ns, subdirs, notes)

    # -- zones -------------------------------------------------------------

    def zone_for(self, rel: str) -> Zone | None:
        """The most specific zone containing ``rel``, or None."""
        best: Zone | None = None
        for zone in self.config.zones:
            if rel == zone.path or rel.startswith(zone.path + "/"):
                if best is None or len(zone.path) > len(best.path):
                    best = zone
        return best

    def mode_for(self, rel: str) -> str:
        zone = self.zone_for(rel)
        return zone.mode if zone else READ_ONLY

    def check_writable(self, rel: str) -> str:
        """Return the zone mode of ``rel`` or raise ``read_only_zone``.

        Both ``rel`` and the path it resolves to must be writable: a symlink in a
        writable zone must not reach a read-only one.
        """
        real = self.rel(self.resolve(rel))
        for path in (rel, real):
            if self.mode_for(path) != READ_ONLY:
                continue
            where = "a read-only zone" if self.zone_for(path) else "no zone, so it is read-only"
            via = f"{rel} resolves to {real}, which is in " if path != rel else f"{rel} is in "
            raise EpistemeError(
                READ_ONLY_ZONE, f"{via}{where}. Notes there are changed outside this server."
            )
        return self.mode_for(real)

    @property
    def memory_zone(self) -> Zone | None:
        return next((z for z in self.config.zones if z.mode == MEMORY), None)

    @property
    def docs_zones(self) -> list[Zone]:
        return [z for z in self.config.zones if z.mode == DOCS]

    @property
    def session_zone(self) -> Zone:
        """The zone of the session state; load_config always leaves one."""
        return next(z for z in self.config.zones if z.mode == SESSION)

    @property
    def plan_zone(self) -> Zone:
        """The zone of the plan copies; load_config always leaves one."""
        return next(z for z in self.config.zones if z.mode == PLAN)

    # -- writes ------------------------------------------------------------

    def _stage(self, rel: str, text: str) -> tuple[Path, str]:
        """Resolve ``rel`` and write ``text`` to a temporary file beside it."""
        path = self.resolve(rel)
        if not path.parent.is_dir():
            make_private_dir(path.parent)
        # The parent may have been created through a symlink: check again.
        self.resolve(rel)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return path, tmp

    def write_atomic(self, rel: str, text: str) -> Path:
        """Write ``text`` to ``rel`` through a temporary file in the same folder."""
        path, tmp = self._stage(rel, text)
        try:
            _replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return path

    def update_recall_groups(self, change: Callable[[Recall], list[list[str]]]) -> Recall:
        """Write to ``[recall] groups`` of episteme.toml what ``change`` makes of the file's.

        Reading the file, ``change`` and the write all run under ``write_lock``, so a change
        another process made in between is kept. The rest of the file stays as it is, the new
        text goes through the startup parser before it is written, and the config of this
        process is updated; other processes see it from their next start.
        """
        path = self.root / CONFIG_FILE
        with self.write_lock():
            text = path.read_text(encoding="utf-8")
            text = _with_recall_groups(text, change(_parse_recall(text)))
            recall = _parse_recall(text)
            self._write_config(text)
        self.config = replace(self.config, recall=recall)
        return recall

    def _write_config(self, text: str) -> None:
        """Replace episteme.toml with ``text``, keeping the file mode."""
        path = self.root / CONFIG_FILE
        mode = stat.S_IMODE(os.stat(path).st_mode)
        self.write_atomic(CONFIG_FILE, text)
        os.chmod(path, mode)

    def zone_removed_text(self, name: str) -> str:
        """The text of episteme.toml without zone ``name``, checked by the startup parser.

        Call it under ``write_lock``; ``not_found`` if the file has no such zone any more.
        """
        text = _without_zone((self.root / CONFIG_FILE).read_text(encoding="utf-8"), name)
        if text is None:
            raise EpistemeError(
                NOT_FOUND,
                f'zone "{name}" is not in episteme.toml any more. '
                "Another process removed it: restart the server.",
            )
        try:
            _load_zones(tomllib.loads(text))
        except StartupError as exc:
            raise invalid(f"{exc} Fix episteme.toml by hand and try again.") from exc
        return text

    def write_zones(self, text: str) -> None:
        """Write ``text`` (from ``zone_removed_text``) to episteme.toml and reload the zones.

        Call it under ``write_lock``; other processes see the change from their next start.
        """
        zones = _load_zones(tomllib.loads(text))
        self._write_config(text)
        self.config = replace(self.config, zones=zones)

    def create_exclusive(self, rel: str, text: str) -> bool:
        """Create ``rel`` only if it does not exist yet; False if it already does."""
        path, tmp = self._stage(rel, text)
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        finally:
            os.unlink(tmp)
        return True

    @contextmanager
    def write_lock(self) -> Generator[None]:
        """Hold a vault-wide lock between processes (``.index/write.lock``) while revising."""
        try:
            lock_dir = self.root / ".index"
            make_private_dir(lock_dir)
            lock_path = lock_dir / "write.lock"
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, FILE_MODE)
            fh = os.fdopen(fd, "a+b")  # closed below
        except OSError:  # read-only vault: the freshness check in NoteFile.save still applies
            yield
            return
        with fh:
            locked = _lock_file(fh)
            try:
                yield
            finally:
                if locked:
                    _unlock_file(fh)

    def remove(self, rel: str) -> None:
        """Delete ``rel``. Only ``revise`` uses it, to move a memory to its new folder."""
        os.unlink(self.resolve(rel))
