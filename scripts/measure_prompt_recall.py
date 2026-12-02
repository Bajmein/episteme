"""Measure what the per-message recall delivers, whether it is read and which word brought it.

    uv run scripts/measure_prompt_recall.py --vault <vault> [--transcripts <dir>]... \
        [--days 30] [--top 30] [--show] [--examples 15] [--suggest]

Read-only: walks the Claude Code transcripts (``<config dir>/projects/**/*.jsonl``, without
the ``subagents/`` ones) and reads the delivered notes with ``parse``; it never opens or
creates the index, never reads ``activity.db`` and writes nothing. Each recall block of the
``UserPromptSubmit`` hook is one delivery per memory: the message that triggered it (by
``parentUuid``), the words of that message (or of the reply before it) that are among the
memory's title, tags and keywords, and whether a ``read`` of the memory came in the same
turn, later in the session or never. ``--transcripts`` repeats to measure several config
directories; the default is ``$CLAUDE_CONFIG_DIR/projects`` or ``~/.claude/projects``.
Without ``--show`` no message text is printed. ``--suggest`` adds the words of your messages
that brought memories ``SUGGEST_MIN`` times or more and were never read, as ``[recall] ignore``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from episteme import prompting
from episteme.markdown import parse, tokens
from episteme.vault import Vault

DEFAULT_DAYS = 30
DEFAULT_TOP = 30
DEFAULT_EXAMPLES = 15
SNIPPET = 80
SUGGEST_MIN = 5  # deliveries a word needs, all unread, to be suggested
REPLY_SUFFIX = " (respuesta)"
RECALL_HEADER = "episteme · memorias que pueden venir al caso"
QUEUED = "queued_command"  # attachment of a message typed while the agent was working
MAX_HOPS = 50  # attachments walked up from a recall to its message
PERSON, HARNESS, NO_MESSAGE = "persona", "claude-code", "sin mensaje"
IN_TURN, LATER, NEVER = "turno", "después", "no"
NO_TERM, NOT_FOUND = "(sin término)", "(nota no encontrada)"
OWN, SHARED, FOREIGN = "propio", "_shared", "otro proyecto"
_PATH = re.compile(r"\(([^()]+\.md)\)")
_PROJECT = re.compile(r"^- \[[^\]]* · ([^\]]+)\]")


class Delivery(NamedTuple):
    session: str
    uuid: str
    at: str
    origin: str
    prompt: str
    path: str
    foreign: str
    terms: tuple[str, ...]
    read: str


class Turns(NamedTuple):
    """One transcript, indexed: entries by uuid, message positions, reads and prior replies."""

    by_uuid: dict[str, tuple[int, dict]]
    prompts: list[int]
    reads: list[tuple[int, set[str]]]
    replies: dict[str, str]


def default_transcripts() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "projects"


def _entries(path: Path) -> list[dict]:
    """The JSON objects of a transcript; a broken line (a cut transcript) is skipped."""
    out: list[dict] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                out.append(value)
    return out


def _blocks(entry: dict) -> list[Any]:
    content = (entry.get("message") or {}).get("content")
    return content if isinstance(content, list) else []


def _texts(entry: dict) -> list[str]:
    return [b["text"] for b in _blocks(entry) if isinstance(b, dict) and b.get("type") == "text"]


def _prompt(entry: dict) -> str | None:
    """The text of a message (``user``, or typed mid-turn), or None for anything else."""
    if entry.get("type") == "attachment":
        a = entry.get("attachment") or {}
        queued = a.get("prompt") if a.get("type") == QUEUED else None
        return queued if isinstance(queued, str) else None
    if entry.get("type") != "user":
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    texts = _texts(entry)
    return "\n".join(texts) if texts else None


def _norm(note: str) -> str:
    note = note.strip().replace("\\", "/").removesuffix(".md")
    return note[2:] if note.startswith("./") else note


def _is_read_call(block: Any) -> bool:
    """A ``tool_use`` block of episteme's ``read`` (any MCP server name holding episteme)."""
    if not isinstance(block, dict) or block.get("type") != "tool_use":
        return False
    name = str(block.get("name") or "")
    return name.startswith("mcp__") and "episteme" in name and name.endswith("__read")


def _asked(args: dict) -> set[str]:
    many = args.get("notes")
    asked = [args.get("note"), *(many if isinstance(many, list) else [])]
    return {_norm(n) for n in asked if isinstance(n, str)}


def _read_notes(entry: dict) -> set[str]:
    """Notes the episteme ``read`` calls of an assistant entry asked for."""
    notes: set[str] = set()
    for b in _blocks(entry):
        if _is_read_call(b):
            notes |= _asked(b.get("input") or {})
    return notes


def _turns(entries: list[dict]) -> Turns:
    turns = Turns({}, [], [], {})
    reply = ""
    for i, e in enumerate(entries):
        uuid = str(e.get("uuid") or "")
        turns.by_uuid[uuid] = (i, e)
        if e.get("type") == "assistant":
            reply = "\n".join(_texts(e)) or reply
            if notes := _read_notes(e):
                turns.reads.append((i, notes))
        elif _prompt(e) is not None:
            turns.prompts.append(i)
            turns.replies[uuid] = reply
    return turns


def _hook_text(entry: dict) -> str:
    """The text a ``UserPromptSubmit`` hook added, or empty for any other entry."""
    a = entry.get("attachment") or {}
    if a.get("type") != "hook_additional_context" or a.get("hookEvent") != "UserPromptSubmit":
        return ""
    content = a.get("content")
    if isinstance(content, list):
        return "\n".join(c for c in content if isinstance(c, str))
    return content if isinstance(content, str) else ""


def _recall_lines(entry: dict) -> list[str]:
    """The memory lines of the recall block of a ``UserPromptSubmit`` attachment."""
    lines = _hook_text(entry).splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith(RECALL_HEADER)), None)
    if start is None:
        return []
    block = lines[start + 1 :]
    end = next((i for i, ln in enumerate(block) if not ln.startswith("- ")), len(block))
    return block[:end]


class Strong:
    """The words of a memory's title, tags and keywords, read once per path."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.cache: dict[str, set[str] | None] = {}

    def __call__(self, rel: str) -> set[str] | None:
        if rel not in self.cache:
            self.cache[rel] = self._load(rel)
        return self.cache[rel]

    def _load(self, rel: str) -> set[str] | None:
        try:
            note = parse((self.vault.root / rel).read_text(encoding="utf-8"), rel)
        except (OSError, UnicodeDecodeError):
            return None
        words = set(tokens(note.title or ""))
        for key in ("tags", "keywords"):
            for item in prompting._as_list(note.frontmatter.get(key)):
                words.update(tokens(item))
        return words


def _terms(strong: set[str] | None, prompt: str, reply: str) -> tuple[str, ...]:
    """Message words among the memory's strong words; else the reply's, marked; else none."""
    if strong is None:
        return (NOT_FOUND,)
    hits = [t for t in prompting._recall_terms(prompt) if t in strong]
    if hits:
        return tuple(hits)
    hits = [f"{t}{REPLY_SUFFIX}" for t in prompting._reply_terms(reply) if t in strong]
    return tuple(hits) or (NO_TERM,)


def _read_state(turns: Turns, at: int, path: str) -> str:
    names = {_norm(path), Path(path).stem}
    pos = bisect_right(turns.prompts, at)
    end = turns.prompts[pos] if pos < len(turns.prompts) else None
    later = False
    for i, notes in turns.reads:
        if i > at and notes & names:
            if end is None or i < end:
                return IN_TURN
            later = True
    return LATER if later else NEVER


def _origin(turns: Turns, entry: dict) -> tuple[str, str, str]:
    """(origin, message, previous reply) of the message a recall answers, above other hooks."""
    parent = str(entry.get("parentUuid") or "")
    for _ in range(MAX_HOPS):
        _i, msg = turns.by_uuid.get(parent, (0, {}))
        prompt = _prompt(msg)
        if prompt is not None:
            harness = prompt.lstrip().startswith(prompting.HARNESS_PREFIXES)
            return HARNESS if harness else PERSON, prompt, turns.replies.get(parent, "")
        if msg.get("type") != "attachment":
            break
        parent = str(msg.get("parentUuid") or "")
    return NO_MESSAGE, "", ""


def _new_recall(entry: dict, since: str, seen: set[str]) -> list[str]:
    """The recall lines of an attachment not counted yet and inside the window."""
    if entry.get("type") != "attachment":
        return []
    if str(entry.get("timestamp") or "") < since:
        return []
    uuid = str(entry.get("uuid") or "")
    lines = _recall_lines(entry)
    if not lines or uuid in seen:
        return []
    seen.add(uuid)
    return lines


def _memory_of(line: str) -> tuple[str, str] | None:
    """(path, project of another group member or empty) of a recall line; None without a path."""
    found = _PATH.findall(line)
    if not found:
        return None
    project = _PROJECT.match(line)
    return found[-1], project.group(1) if project else ""


def _file_deliveries(path: Path, strong: Strong, since: str, seen: set[str]) -> Iterator[Delivery]:
    entries = _entries(path)
    turns = _turns(entries)
    for i, e in enumerate(entries):
        lines = _new_recall(e, since, seen)
        origin, prompt, reply = _origin(turns, e) if lines else (NO_MESSAGE, "", "")
        for rel, project in filter(None, map(_memory_of, lines)):
            yield Delivery(
                path.stem, str(e.get("uuid") or ""), str(e.get("timestamp") or ""), origin,
                prompt, rel, project, _terms(strong(rel), prompt, reply),
                _read_state(turns, i, rel),
            )


def _transcripts(dirs: list[Path], since: float) -> Iterator[Path]:
    for d in dirs:
        for p in sorted(d.rglob("*.jsonl")):
            if "subagents" not in p.relative_to(d).parts and p.stat().st_mtime >= since:
                yield p


def collect(vault_root: Path, dirs: list[Path], days: int = DEFAULT_DAYS) -> list[Delivery]:
    """Every recall delivery of the transcripts under ``dirs`` (``days`` 0: all of them)."""
    strong = Strong(Vault(Path(vault_root)))
    cutoff = datetime.now(UTC) - timedelta(days=days)
    since = cutoff.strftime("%Y-%m-%dT%H:%M:%S") if days > 0 else ""
    mtime = cutoff.timestamp() if days > 0 else 0.0
    seen: set[str] = set()
    out: list[Delivery] = []
    for path in _transcripts(dirs, mtime):
        out.extend(_file_deliveries(path, strong, since, seen))
    return out


def _pct(part: int, total: int) -> str:
    return f"{part / total:.1%}" if total else "0.0%"


def _is_read(d: Delivery) -> bool:
    return d.read != NEVER


def _source(d: Delivery) -> str:
    if d.foreign:
        return FOREIGN
    return SHARED if f"/{SHARED}/" in f"/{d.path}" else OWN


def _render_summary(ds: list[Delivery]) -> list[str]:
    n = len(ds)
    reads = Counter(d.read for d in ds)
    return [
        "# Medición del recall por mensaje",
        "",
        f"- Sesiones: {len({d.session for d in ds})}",
        f"- Mensajes con recall: {len({d.uuid for d in ds})}",
        f"- Entregas (memoria sugerida en un mensaje): {n}",
        f"- Leídas en el mismo turno: {reads[IN_TURN]} ({_pct(reads[IN_TURN], n)})",
        f"- Leídas después, en la misma sesión: {reads[LATER]} ({_pct(reads[LATER], n)})",
        f"- Nunca leídas: {reads[NEVER]} ({_pct(reads[NEVER], n)})",
    ]


def _render_split(title: str, ds: list[Delivery], key: Any) -> list[str]:
    groups: dict[str, list[Delivery]] = defaultdict(list)
    for d in ds:
        groups[key(d)].append(d)
    out = ["", f"## {title}", "", "| grupo | entregas | leídas | % leídas |", "|---|---|---|---|"]
    for name, g in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        read = sum(1 for d in g if _is_read(d))
        out.append(f"| {name} | {len(g)} | {read} | {_pct(read, len(g))} |")
    return out


def _render_terms(ds: list[Delivery], top: int) -> list[str]:
    stats: dict[str, list[Delivery]] = defaultdict(list)
    for d in ds:
        for t in d.terms:
            stats[t].append(d)

    def unread(item: tuple[str, list[Delivery]]) -> tuple[int, str]:
        return -sum(1 for d in item[1] if not _is_read(d)), item[0]

    out = [
        "",
        f"## Términos disparadores (los {top} con más entregas nunca leídas)",
        "",
        "| término | entregas | leídas | % leídas | memorias | mensajes |",
        "|---|---|---|---|---|---|",
    ]
    for term, g in sorted(stats.items(), key=unread)[:top]:
        read = sum(1 for d in g if _is_read(d))
        out.append(
            f"| {term} | {len(g)} | {read} | {_pct(read, len(g))} "
            f"| {len({d.path for d in g})} | {len({d.uuid for d in g})} |"
        )
    return out


def _render_examples(ds: list[Delivery], examples: int) -> list[str]:
    out = ["", "## Ejemplos de entregas nunca leídas", ""]
    for d in [d for d in ds if not _is_read(d)][:examples]:
        snippet = " ".join(d.prompt.split())[:SNIPPET]
        out.append(f"- «{snippet}» → {d.path} ({', '.join(d.terms)}; {d.origin})")
    return out if len(out) > 3 else [*out, "- (ninguna)"]


def _word_counts(ds: list[Delivery]) -> dict[str, list[int]]:
    """Per word of the person's messages (or of the reply before): [deliveries, read]."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for d in ds:
        if d.origin != PERSON:
            continue
        words = {t.removesuffix(REPLY_SUFFIX) for t in d.terms if not t.startswith("(")}
        for w in words:
            counts[w][0] += 1
            counts[w][1] += _is_read(d)
    return counts


def _render_suggest(ds: list[Delivery], ignored: frozenset[str]) -> list[str]:
    counts = _word_counts(ds)
    never_read = [(w, n) for w, (n, read) in counts.items() if n >= SUGGEST_MIN and not read]
    words = sorted((x for x in never_read if x[0] not in ignored), key=lambda x: (-x[1], x[0]))
    out = [
        "",
        "## Palabras para `[recall] ignore`",
        "",
        f"Palabras de tus mensajes con {SUGGEST_MIN} entregas o más y ninguna leída. Añádelas "
        "a las que ya tengas en episteme.toml; valen desde la sesión siguiente.",
        "",
    ]
    if not words:
        return [*out, "- (ninguna)"]
    out += [f"- {w} ({n})" for w, n in words]
    toml = json.dumps([w for w, _ in words], ensure_ascii=False)
    return [*out, "", "```toml", "[recall]", f"ignore = {toml}", "```"]


def render(ds: list[Delivery], top: int, examples: int, show: bool) -> str:
    out = _render_summary(ds)
    out += _render_split("Por origen del mensaje", ds, lambda d: d.origin)
    out += _render_terms(ds, top)
    out += _render_split("Por procedencia de la memoria", ds, _source)
    if show:
        out += _render_examples(ds, examples)
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vault", required=True, type=Path)
    ap.add_argument(
        "--transcripts", action="append", type=Path,
        help="a Claude Code projects directory; repeat it for several (default: "
        "$CLAUDE_CONFIG_DIR/projects or ~/.claude/projects)",
    )
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS, help="window; 0 takes everything")
    ap.add_argument("--top", type=int, default=DEFAULT_TOP)
    ap.add_argument("--examples", type=int, default=DEFAULT_EXAMPLES)
    ap.add_argument("--show", action="store_true", help="print unread examples with message text")
    ap.add_argument(
        "--suggest", action="store_true", help="print the words to add to [recall] ignore"
    )
    args = ap.parse_args(argv)
    deliveries = collect(args.vault, args.transcripts or [default_transcripts()], args.days)
    report = render(deliveries, args.top, args.examples, args.show)
    if args.suggest:
        ignored = Vault(args.vault).config.recall.ignore
        report += "\n".join(_render_suggest(deliveries, ignored)) + "\n"
    sys.stdout.buffer.write(report.encode("utf-8"))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
