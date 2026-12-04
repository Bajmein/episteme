"""Memory schema: constants, validation, key order, similarity and NoteFile."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from episteme.errors import INVALID_SCHEMA, NOT_FOUND, EpistemeError, invalid
from episteme.index import NOTE_MAX_BYTES, STOPWORDS_ES, as_date
from episteme.markdown import (
    dump_frontmatter,
    load_frontmatter,
    normalize_tag,
    split_frontmatter,
    tokens,
)
from episteme.memory.secrets import _strings_in
from episteme.names import NOT_RESERVED, WINDOWS_NAMES_HINT
from episteme.vault import MEMORY

if TYPE_CHECKING:
    from episteme.engine import Engine


FOLDERS = {
    "decision": "decisions",
    "lesson": "lessons",
    "error": "errors",
    "constraint": "constraints",
    "preference": "preferences",
    "session": "sessions",
    "reminder": "reminders",
    "insight": "insights",
}
TYPES = tuple(FOLDERS)
STATUSES = ("active", "superseded", "speculative", "archived")
KEY_ORDER = (
    "type",
    "kind",
    "description",
    "project",
    "priority",
    "status",
    "created",
    "valid_until",
    "tags",
    "keywords",
    "files",
    "supersedes",
    "related",
    "contradicts",
    "source",
    "agent",
    "helpful",
    "due",
    "flagged",
)
OMIT_WHEN_EMPTY = {
    "valid_until",
    "due",
    "source",
    "agent",
    "supersedes",
    "related",
    "contradicts",
    "tags",
    "keywords",
    "files",
    "description",
}
DUPLICATE = 0.8
SHARED = "_shared"
FILES_ENTRY_MAX = 512  # characters of one ``files`` entry
KEYWORD_CHARS = 60
KEYWORDS_MAX = 12
DESCRIPTION_MAX = 160
AGENT_MAX = 64
SIMILAR = 0.5
MIN_CONTEXT_SCORE = 0.25  # task context: memories and notes below this are left out
ACTIONS = ("edit", "append", "set", "supersede", "feedback", "archive", "dismiss")
MEMORY_ACTIONS = ("supersede", "feedback", "archive", "dismiss")
UPCOMING_DAYS = 7
PRIORITY_MIN = 1
PRIORITY_MAX = 5
DEFAULT_PRIORITY = 3
HIGH_PRIORITY = 4  # decisions and constraints
DEDUP_MIN_TOKEN = 3


def kind_for(type_: str) -> str:
    if type_ == "session":
        return "episodic"
    if type_ in ("lesson", "error", "constraint"):
        return "procedural"
    return "semantic"


def default_priority(type_: str) -> int:
    return HIGH_PRIORITY if type_ in ("decision", "constraint") else DEFAULT_PRIORITY


def schema_error(message: str) -> EpistemeError:
    return EpistemeError(INVALID_SCHEMA, message)


def _is_date(value: Any) -> bool:
    return isinstance(value, dt.date) or (
        isinstance(value, str) and as_date(value) is not None and len(value.strip()) == 10
    )


def _is_plain_int(value: Any, minimum: int | None = None) -> bool:
    """True for a real int (not a bool), at least ``minimum`` when given."""
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return minimum is None or value >= minimum


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# A folder name on every platform: no Windows device name and no final dot (names.py).
_PROJECT_NAME = re.compile(NOT_RESERVED + r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}(?<!\.)")
_GLOB_ALL = frozenset("*?/.")


def _matches_all(clean: str) -> bool:
    """True for a pattern of only ``*?/.`` with a wildcard, or only dots and an optional ``/``."""
    chars = set(clean)
    if chars <= _GLOB_ALL and not chars.isdisjoint("*?"):
        return True
    return set(clean.removesuffix("/")) == {"."}


def check_files(files: Any) -> None:
    """Reject a ``files`` entry that is too long or matches every file (``*``, ``**/*``)."""
    for entry in _strings_in(files):
        if len(entry) > FILES_ENTRY_MAX:
            raise invalid(
                f"a files entry has more than {FILES_ENTRY_MAX} characters. "
                "Name the file or use a shorter pattern."
            )
        clean = entry.strip().replace("\\", "/").removeprefix("./")
        if _matches_all(clean):
            raise invalid(
                f'files entry "{clean}" matches every file. '
                'Name the files or use a narrower pattern, e.g. "src/**/*.py".'
            )


def _check_type(fm: dict[str, Any]) -> None:
    type_ = fm.get("type")
    if type_ not in TYPES:
        raise schema_error(f"type must be one of {', '.join(TYPES)}, got {type_!r}.")


def _check_project(fm: dict[str, Any]) -> None:
    project = fm.get("project")
    if not isinstance(project, str) or not project.strip():
        raise schema_error("project is required.")
    if not _PROJECT_NAME.fullmatch(project):
        raise schema_error(
            "project must be 1-64 letters, digits, dots, hyphens or underscores and not start "
            f"with a dot or hyphen, got {project!r}. {WINDOWS_NAMES_HINT}"
        )


def _check_priority(fm: dict[str, Any]) -> None:
    priority: Any = fm.get("priority")
    if not _is_plain_int(priority, PRIORITY_MIN) or priority > PRIORITY_MAX:
        raise schema_error(f"priority must be 1-5, got {priority!r}.")


def _check_status(fm: dict[str, Any]) -> None:
    if fm.get("status") not in STATUSES:
        raise schema_error(
            f"status must be one of {', '.join(STATUSES)}, got {fm.get('status')!r}."
        )


def _check_created(fm: dict[str, Any]) -> None:
    if not _is_date(fm.get("created")):
        raise schema_error(f"created must be a date YYYY-MM-DD, got {fm.get('created')!r}.")


def _check_optional_dates(fm: dict[str, Any]) -> None:
    for key in ("due", "valid_until"):
        if fm.get(key) is not None and not _is_date(fm[key]):
            raise schema_error(f"{key} must be a date YYYY-MM-DD, got {fm[key]!r}.")


def _check_reminder_due(fm: dict[str, Any]) -> None:
    """A reminder without due waits for the next session; ``_shared`` has none, so needs due."""
    if fm.get("type") == "reminder" and fm.get("due") is None and fm.get("project") == "_shared":
        raise schema_error("reminder in _shared needs due (YYYY-MM-DD).")


def _check_string_lists(fm: dict[str, Any]) -> None:
    for key in ("files", "tags", "keywords"):
        value = fm.get(key)
        if value is not None and not _is_str_list(value):
            raise schema_error(f"{key} must be a list of strings.")


def _check_keywords(fm: dict[str, Any]) -> None:
    keywords = fm.get("keywords") or []
    if any(not k.strip() or len(k) > KEYWORD_CHARS for k in keywords):
        raise schema_error(
            f"keywords must be non-empty strings of at most {KEYWORD_CHARS} characters."
        )
    if len(keywords) > KEYWORDS_MAX:
        raise schema_error(f"keywords has {len(keywords)} items; the limit is {KEYWORDS_MAX}.")


_LINE_BREAKS = ("\n", "\r", " ", " ")


def _has_line_break(text: str) -> bool:
    return any(c in text for c in _LINE_BREAKS)


def _too_long(text: str) -> bool:
    return len(text) > DESCRIPTION_MAX


def _description_problem(description: Any) -> str | None:
    """What is wrong with a ``description`` value, or ``None`` when it is fine."""
    if not isinstance(description, str):
        return "description must be a string. Pass one line of text."
    if _has_line_break(description):
        return "description must be a single line. Remove the line breaks."
    if _too_long(description):
        return (
            f"description has {len(description)} characters; the limit is {DESCRIPTION_MAX}. "
            "Shorten it."
        )
    return None


def _check_description(fm: dict[str, Any]) -> None:
    problem = _description_problem(fm.get("description"))
    if fm.get("description") is not None and problem:
        raise schema_error(problem)


def _check_tags(fm: dict[str, Any]) -> None:
    for tag in fm.get("tags") or []:
        if not tag or any(c in tag for c in ": #\t"):
            raise schema_error(
                f'tag "{tag}" has ":", "#" or spaces. Nest tags with "/", e.g. dominio/auth.'
            )


def _check_agent(fm: dict[str, Any]) -> None:
    agent = fm.get("agent")
    if agent is None:
        return
    if not isinstance(agent, str) or "\n" in agent or len(agent) > AGENT_MAX:
        raise schema_error(f"agent must be a one-line string of at most {AGENT_MAX} characters.")


def _check_helpful(fm: dict[str, Any]) -> None:
    helpful = fm.get("helpful")
    if helpful is not None and not _is_plain_int(helpful, 0):
        raise schema_error(f"helpful must be an integer >= 0, got {helpful!r}.")


def _check_flagged(fm: dict[str, Any]) -> None:
    if fm.get("flagged") is not None and not isinstance(fm["flagged"], bool):
        raise schema_error("flagged must be true or false.")


# Run in this order: the first failing check raises.
_CHECKS = (
    _check_type,
    _check_project,
    _check_priority,
    _check_status,
    _check_created,
    _check_optional_dates,
    _check_reminder_due,
    _check_string_lists,
    _check_keywords,
    _check_description,
    _check_tags,
    _check_agent,
    _check_helpful,
    _check_flagged,
)


def validate(fm: dict[str, Any]) -> None:
    """Check a memory's frontmatter; raise ``invalid_schema`` naming the field."""
    for check in _CHECKS:
        check(fm)


def _is_omitted(key: str, value: Any) -> bool:
    if key in OMIT_WHEN_EMPTY and value in (None, "", []):
        return True
    return key == "flagged" and value is False


def ordered(fm: dict[str, Any]) -> dict[str, Any]:
    """Schema key order; empty optional keys dropped; unknown keys kept at the end."""
    out: dict[str, Any] = {}
    for key in KEY_ORDER:
        if key in fm and not _is_omitted(key, fm[key]):
            out[key] = fm[key]
    for key, value in fm.items():
        if key not in out and key not in KEY_ORDER:
            out[key] = value
    return out


def _date_arg(name: str, value: str | None) -> dt.date | None:
    if value is None or value == "":
        return None
    try:
        return dt.date.fromisoformat(value.strip())
    except (ValueError, AttributeError) as exc:
        raise schema_error(f"{name} must be a date YYYY-MM-DD, got {value!r}.") from exc


def similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def tag_key(tag: str) -> str:
    """The tag's last segment without case, "-" or "_": variants of one topic share it."""
    return normalize_tag(tag).rsplit("/", 1)[-1].replace("-", "").replace("_", "")


def dedup_tokens(title: str, body: str) -> set[str]:
    toks = tokens(f"{title}\n{body}", min_len=DEDUP_MIN_TOKEN)
    return {t for t in toks if t not in STOPWORDS_ES}


def wikilink(engine: Engine, rel: str) -> str:
    """``[[name]]`` when the bare name resolves back to ``rel``, else ``[[path]]``."""
    stem = PurePosixPath(rel).name.removesuffix(".md")
    target = stem if engine.index.resolver().resolve_quiet(stem) == rel else rel[:-3]
    return f"[[{target}]]"


class StaleNote(Exception):  # noqa: N818 - internal signal, never reaches a tool
    """The note changed on disk after ``NoteFile`` read it."""


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class NoteFile:
    """A note split into raw frontmatter and body, so a body edit keeps the YAML byte-exact."""

    def __init__(self, engine: Engine, rel: str) -> None:
        self.engine = engine
        self.rel = rel
        raw_text = engine.vault.resolve(rel).read_text(encoding="utf-8")
        self.digest = _digest(raw_text)
        text = raw_text.replace("\r\n", "\n")
        lines = text.split("\n")
        raw, fm_end = split_frontmatter(lines)
        self.fm_end = fm_end
        self.head = "\n".join(lines[:fm_end]) + "\n" if fm_end else ""
        self.body = "\n".join(lines[fm_end:])
        self.fm, self.fm_valid, self.fm_error = load_frontmatter(raw)
        self.fm_changed = False

    def set_fields(self, fields: dict[str, Any]) -> list[str]:
        if not self.fm_valid:
            raise invalid(
                f"{self.rel} has invalid frontmatter ({self.fm_error}). Fix the YAML by hand first."
            )
        changed = []
        for key, value in fields.items():
            if value is None:
                if key in self.fm:
                    del self.fm[key]
                    changed.append(key)
            elif self.fm.get(key) != value:
                self.fm[key] = value
                changed.append(key)
        self.fm_changed = self.fm_changed or bool(changed)
        return changed

    def text(self) -> str:
        if self.fm_changed:
            fm = ordered(self.fm) if self.engine.vault.mode_for(self.rel) == MEMORY else self.fm
            head = dump_frontmatter(fm) if fm else ""
        else:
            head = self.head
        return head + self.body

    def ensure_fresh(self) -> None:
        """Raise ``StaleNote`` if the file no longer has the text this object read."""
        try:
            current = self.engine.vault.resolve(self.rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise EpistemeError(
                NOT_FOUND, f"{self.rel} was moved or deleted while revising it. Search again."
            ) from None
        if _digest(current) != self.digest:
            raise StaleNote(self.rel)

    def save(self) -> None:
        if self.engine.vault.mode_for(self.rel) == MEMORY:
            validate(self.fm)
        text = self.text()
        size = len(text.encode("utf-8"))
        if size > NOTE_MAX_BYTES:
            raise invalid(
                f"{self.rel} would be {size} bytes, the limit is 2 MB. "
                "Shorten it or split it into several memories."
            )
        self.ensure_fresh()  # last check before writing, so a concurrent write is not lost
        self.engine.vault.write_atomic(self.rel, text)
        self.engine.index.reindex(self.rel)


STOPWORDS_EN = frozenset(
    """a an the and or of to in on at for with by from is are was be as it its this that into
    about vs via not""".split()
)
