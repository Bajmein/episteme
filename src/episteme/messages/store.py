"""Message store: ``.index/messages.db``, shared by every server process of a vault.

Unlike ``maintenance.Store`` its methods raise: ``sqlite3.Error`` and ``OSError`` for storage
problems, ``EpistemeError`` for bad arguments (``invalid``, ``not_found``). Callers (the
``messages`` tool, the ``context`` hook mode) translate them. It never goes through
``engine.session()``: it has its own connection and lock.

Concepts:

* An ``Identity`` is who is calling: ``(client, account, session_id)`` plus the project.
  The server fixes it from the client, never from the agent.
* A session gets an address ``<prefix>.<project>.<id>`` the first time it is seen
  (``touch``, or any other call, which touches first).
* ``send`` writes one immutable ``messages`` row and one ``deliveries`` row per recipient, in
  one transaction. A delivery goes ``pending`` -> ``notified`` (``notify``, once) -> ``read``
  (``inbox``) -> ``done`` (``done``, or a reply). ``expired`` is never stored: an unread
  delivery older than ``expire_hours`` reads as expired.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from episteme.errors import NOT_FOUND, EpistemeError, invalid
from episteme.index import Index
from episteme.memory.secrets import find_secrets
from episteme.perms import make_private_dir, restrict_db
from episteme.vault import INDEX_DIR, Messages

RETENTION_DAYS = 90
CONNECT_TIMEOUT_S = 5.0
BUSY_TIMEOUT_MS = 5000
MAX_BODY = 4000
MAX_REMINDERS = 2  # Stop reminders per urgent delivery
MAX_SENDS = 10  # sends allowed since the last human prompt
MIN_ID_LENGTH = 4
MAX_LISTED = 50
ITEM_CHARS = 300  # beyond body and sender: "[id] from …: " and the as_data wrapper
GROUP_PREFIX = "project:"
CLIENTS = ("claude", "agy", "copilot")
OPEN_STATES = ("pending", "notified")
IDLE_MINUTES = 30  # a recipient idle this long gets a warning in send
MAX_HOPS = 8  # replaced_by links followed to the session that took over last
# Copied in plugin/hooks/episteme-messages.py: a waiter lease older than this is an orphan.
WAIT_LIMIT = 3 * 3600 + 55 * 60

# Additive only: several episteme versions share ``.index/``, so never drop or rename.
# ``user_version`` is the number of scripts applied.
_MIGRATIONS = (
    """
    create table if not exists sessions (
        key text primary key, client text, account text, project text, session_id text,
        address text unique, first_seen text, last_seen text, ephemeral int
    );
    create table if not exists messages (
        id integer primary key, sender text, recipient text, thread int, urgent int,
        body text, created text
    );
    create table if not exists deliveries (
        message_id int, session_key text, state text, notified_at text, read_at text,
        done_at text, reminders int default 0,
        primary key (message_id, session_key)
    );
    create index if not exists deliveries_session on deliveries(session_key, state);
    create table if not exists waiters (session_key text primary key, token text, started text);
    create table if not exists budget (
        session_key text primary key, sends int default 0, agent_turns int default 0
    );
    """,
    # Written by the plugin's SessionEnd hook (episteme-messages.py), cleared by ``_touch``.
    "alter table sessions add column left_at text;",
    # The address of the session that took over: same session id in another Claude account
    # (``_touch``) or a /clear in the same server (``Store.replace``). Cleared if it comes back.
    "alter table sessions add column replaced_by text;",
)

_ORPHANS = (
    "delete from deliveries where session_key not in (select key from sessions)",
    "delete from budget where session_key not in (select key from sessions)",
    "delete from waiters where session_key not in (select key from sessions)",
)

_DELIVERY_SELECT = (
    "select m.id, m.sender, m.urgent, m.recipient, m.thread, m.body, m.created "
    "from deliveries d join messages m on m.id = d.message_id "
    "where d.session_key = ? and d.state in ('pending', 'notified') and m.created >= ? "
)


class Address(NamedTuple):
    """A parsed ``<prefix>.<project>.<id>``."""

    prefix: str
    project: str
    id: str


class Notice(NamedTuple):
    """What ``notify`` found: counts and the senders, never the bodies."""

    address: str
    count: int
    urgent: int
    senders: tuple[str, ...]


class Route(NamedTuple):
    """Where a message goes: exactly one of ``to`` and ``reply_to``."""

    to: str | None = None
    reply_to: int | None = None
    urgent: bool = False


@dataclass(frozen=True)
class Identity:
    """The calling session. ``account`` is only for ``claude`` (``default`` without one)."""

    client: str
    account: str
    session_id: str
    project: str
    ephemeral: bool = False

    @property
    def key(self) -> str:
        return f"{self.client}|{self.account}|{self.session_id}"

    @property
    def prefix(self) -> str:
        return _prefix(self.client, self.account)


def _prefix(client: str, account: str) -> str:
    return f"claude-{account}" if client == "claude" else client


def _valid_prefix(prefix: str) -> bool:
    return prefix in ("agy", "copilot") or (
        prefix.startswith("claude-") and len(prefix) > len("claude-")
    )


def parse_address(text: str) -> Address:
    """Split ``<prefix>.<project>.<id>`` from both ends (the project may contain dots).

    Raises ``invalid`` when it does not have that shape.
    """
    prefix, _, rest = text.strip().partition(".")
    project, _, ident = rest.rpartition(".")
    if not all((_valid_prefix(prefix), project, ident)):
        raise invalid(
            f"address {text!r} is not <client>.<project>.<id>. "
            "Use an address from messages(action='who')."
        )
    return Address(prefix, project, ident)


def _migrate(conn: sqlite3.Connection, script: str) -> None:
    """Run one migration; an ``add column`` another server already applied is done."""
    try:
        conn.executescript(script)
    except sqlite3.OperationalError as exc:
        if "duplicate column name" not in str(exc):
            raise


def _now() -> datetime:
    return datetime.now(UTC)


def _live_waiters(conn: sqlite3.Connection, now: datetime) -> set[str]:
    """Session keys whose waiter lease is younger than ``WAIT_LIMIT``."""
    cutoff = (now - timedelta(seconds=WAIT_LIMIT)).isoformat()
    rows = conn.execute("select session_key from waiters where started >= ?", (cutoff,))
    return {row[0] for row in rows}


def _idle_minutes(last_seen: str, now: datetime, waiting: bool) -> int:
    """Whole minutes since ``last_seen``; 0 for a session with a live waiter."""
    if waiting:
        return 0
    return max(0, int((now - datetime.fromisoformat(last_seen)).total_seconds() // 60))


def _boundary_blocks(cfg: Messages, a: str, b: str) -> bool:
    """True when ``isolated`` forbids talking between client prefixes ``a`` and ``b``."""
    return a != b and (a in cfg.isolated or b in cfg.isolated)


class Store:
    """Per-vault message store (see the module docstring)."""

    def __init__(self, vault_root: Path, config: Messages) -> None:
        self.db_path = Path(vault_root) / INDEX_DIR / "messages.db"
        self.config = config
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._pruned = False

    # -- connection ---------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            make_private_dir(self.db_path.parent)
            conn = sqlite3.connect(
                self.db_path,
                timeout=CONNECT_TIMEOUT_S,
                isolation_level=None,
                check_same_thread=False,
            )
            try:
                # Must precede the first table: it only applies to a database without tables.
                conn.execute("pragma auto_vacuum = incremental")
                conn.execute("pragma journal_mode = wal")
                conn.execute(f"pragma busy_timeout = {BUSY_TIMEOUT_MS}")
                restrict_db(self.db_path)
                version = conn.execute("pragma user_version").fetchone()[0]
                for number, script in enumerate(_MIGRATIONS[version:], start=version + 1):
                    _migrate(conn, script)
                    conn.execute(f"pragma user_version = {int(number)}")
            except Exception:
                conn.close()
                raise
            self._conn = conn
        return self._conn

    def _write(self, work: Callable[[sqlite3.Connection, datetime], Any]) -> Any:
        """Run ``work(conn, now)`` in a ``begin immediate`` transaction, with retries."""
        with self._lock:
            conn = self._connect()
            now = _now()
            if not self._pruned:
                self._prune(conn, now)
            return Index._in_transaction(conn, lambda: work(conn, now))

    def _read(self, query: Callable[[sqlite3.Connection, datetime], Any]) -> Any:
        with self._lock:
            return query(self._connect(), _now())

    def _prune(self, conn: sqlite3.Connection, now: datetime) -> None:
        """Delete what is older than ``RETENTION_DAYS``; once per process, the only deletion."""
        cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat()

        def work() -> None:
            conn.execute("delete from messages where created < ?", (cutoff,))
            conn.execute("delete from sessions where last_seen < ?", (cutoff,))
            conn.execute("delete from deliveries where message_id not in (select id from messages)")
            for sql in _ORPHANS:
                conn.execute(sql)

        Index._in_transaction(conn, work)
        self._pruned = True

    def close(self) -> None:
        with self._lock:
            conn, self._conn = self._conn, None
            if conn is not None:
                conn.close()

    # -- sessions -----------------------------------------------------------------------

    def touch(self, who: Identity) -> str:
        """Register ``who`` or refresh ``last_seen``; returns its address."""
        return self._write(lambda conn, now: _touch(conn, who, now))

    def replace(self, old: Identity, new: Identity) -> None:
        """Mark ``old`` as replaced by ``new`` (a /clear), if both exist and ``old`` has none."""
        sql = (
            "update sessions set replaced_by = (select address from sessions where key = ?) "
            "where key = ? and replaced_by is null "
            "and exists (select 1 from sessions where key = ?)"
        )
        self._write(lambda conn, now: conn.execute(sql, (new.key, old.key, new.key)))

    def who(self, caller: Identity, project: str | None = None) -> list[dict[str, Any]]:
        """Sessions seen within ``expire_hours`` that ``caller`` may talk to.

        Skips the caller, projects outside ``[messages] projects`` and clients across the
        ``isolated`` boundary. Each item has ``address``, ``project``, ``last_seen`` and
        ``idle_minutes`` (0 while a live waiter holds the session), plus ``left: True``
        when the session ended (its client's end-of-session hook) and has not come back, and
        ``replaced_by`` (an address, see ``_successor``) when another session took it over.
        """
        self.touch(caller)

        def query(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
            rows = conn.execute(
                "select key, client, account, project, address, last_seen, left_at, replaced_by "
                "from sessions where last_seen >= ? order by last_seen desc",
                (self._expiry_cutoff(now),),
            ).fetchall()
            live = _live_waiters(conn, now)
            return [
                {
                    "address": address,
                    "project": proj,
                    "last_seen": seen,
                    "idle_minutes": _idle_minutes(seen, now, key in live),
                    **_marks(left, self._successor(conn, caller, replaced, now)),
                }
                for key, client, account, proj, address, seen, left, replaced in rows
                if key != caller.key
                and (project is None or proj == project)
                and self._may_reach(caller.prefix, _prefix(client, account), proj)
            ]

        return self._read(query)

    def _may_reach(self, sender_prefix: str, target_prefix: str, project: str) -> bool:
        cfg = self.config
        in_scope = not cfg.projects or project in cfg.projects
        return in_scope and not _boundary_blocks(cfg, sender_prefix, target_prefix)

    def _successor(
        self, conn: sqlite3.Connection, caller: Identity, replaced_by: str | None, now: datetime
    ) -> str | None:
        """The last session of the ``replaced_by`` chain (at most ``MAX_HOPS``), or ``None``
        when there is none, it expired or ``caller`` may not reach it."""
        row = None
        for _ in range(MAX_HOPS):
            if not replaced_by:
                break
            row = conn.execute(
                "select address, client, account, project, last_seen, replaced_by "
                "from sessions where address = ?",
                (replaced_by,),
            ).fetchone()
            replaced_by = row[5] if row else None
        if row is None or row[4] < self._expiry_cutoff(now):
            return None
        address, client, account, project = row[:4]
        reachable = self._may_reach(caller.prefix, _prefix(client, account), project)
        return address if reachable else None

    # -- send ---------------------------------------------------------------------------

    def send(self, sender: Identity, body: str, route: Route) -> dict[str, Any]:
        """Queue ``body`` for ``route.to`` (an address or ``project:<p>``) or as a reply.

        An address of a registered session is queued even if that session is idle (the
        delivery expires after ``expire_hours``); an address never seen is ``not_found``.

        ``reply_to`` is a message id delivered to ``sender``: the reply goes to that
        message's sender in the same thread, and the original is marked ``done``.
        Returns ``{"id": int, "recipients": [address, ...]}``, plus ``warnings`` when a
        recipient given by address has been idle ``IDLE_MINUTES`` or more (see
        ``_idle_warning``); it is still queued. Raises ``invalid`` for a bad
        body (empty, over ``MAX_BODY``, looks like a secret), both or neither of
        ``to``/``reply_to``, a target across the ``isolated`` boundary or outside
        ``projects``, or more than ``MAX_SENDS`` sends since the last human prompt;
        ``not_found`` for an unknown address or message id.
        """
        _check_body(body)
        _check_route(route)
        self._check_sender_project(sender)

        def work(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
            address = _touch(conn, sender, now)
            self._spend_budget(conn, sender)
            thread, target = _thread_and_target(conn, sender, route)
            recipients = self._resolve(conn, sender, target, now)
            stamp = now.isoformat()
            message = (address, target, thread, int(route.urgent), body, stamp)
            message_id = _store_message(conn, message, [key for key, _ in recipients])
            if route.reply_to is not None:
                _finish(conn, sender.key, [route.reply_to], stamp)
            result: dict[str, Any] = {
                "id": message_id,
                "recipients": [addr for _, addr in recipients],
            }
            if not target.strip().startswith(GROUP_PREFIX):
                warning = self._idle_warning(conn, sender, recipients[0][1], now)
                if warning:
                    result["warnings"] = [warning]
            return result

        return self._write(work)

    def _check_sender_project(self, sender: Identity) -> None:
        """``invalid`` when ``sender`` speaks for a project outside ``[messages] projects``."""
        projects = self.config.projects
        if projects and sender.project not in projects:
            raise invalid(
                f"project {sender.project!r} is outside [messages] projects, so it cannot send. "
                "Work from one of those projects."
            )

    def _spend_budget(self, conn: sqlite3.Connection, sender: Identity) -> None:
        conn.execute("insert or ignore into budget(session_key) values (?)", (sender.key,))
        sends = conn.execute(
            "select sends from budget where session_key = ?", (sender.key,)
        ).fetchone()[0]
        if sends >= MAX_SENDS:
            raise invalid("message budget for this turn spent; wait for the user.")
        conn.execute("update budget set sends = sends + 1 where session_key = ?", (sender.key,))

    def _resolve(
        self, conn: sqlite3.Connection, sender: Identity, target: str, now: datetime
    ) -> list[tuple[str, str]]:
        """``(session key, address)`` of every recipient of ``target``."""
        target = target.strip()
        if target.startswith(GROUP_PREFIX):
            recipients = self._group(conn, sender, target[len(GROUP_PREFIX) :].strip(), now)
            if not recipients:
                raise invalid(f"no session to reach with {target!r}. Check messages(action='who').")
            return recipients
        return [self._resolve_address(conn, sender, target)]

    def _resolve_address(
        self, conn: sqlite3.Connection, sender: Identity, target: str
    ) -> tuple[str, str]:
        parse_address(target)
        row = conn.execute(
            "select key, client, account, project from sessions where address = ?", (target,)
        ).fetchone()
        if row is None:
            raise EpistemeError(
                NOT_FOUND, f"no session has address {target!r}. Check messages(action='who')."
            )
        key, client, account, project = row
        if key == sender.key:
            raise invalid("you cannot send a message to yourself. Pick another address.")
        if not self._may_reach(sender.prefix, _prefix(client, account), project):
            raise invalid(
                f"{target!r} is outside this vault's messaging scope "
                "([messages] projects/isolated). Pick another address."
            )
        return key, target

    def _idle_warning(
        self, conn: sqlite3.Connection, sender: Identity, address: str, now: datetime
    ) -> dict[str, Any] | None:
        """``{"to", "idle_minutes", "alternatives"}`` when ``address`` is idle, left or was
        replaced, else ``None``; plus ``"left": True`` and ``"replaced_by"`` (``_successor``).

        A live waiter counts as active. ``alternatives``: the replacement, then newer,
        unexpired, reachable sessions of the same prefix and project, most recent first.
        """
        key, client, account, project, seen, left, replaced = conn.execute(
            "select key, client, account, project, last_seen, left_at, replaced_by "
            "from sessions where address = ?",
            (address,),
        ).fetchone()
        successor = self._successor(conn, sender, replaced, now)
        idle = _idle_minutes(seen, now, key in _live_waiters(conn, now))
        if not _worth_warning(idle, left, successor):
            return None
        rows = conn.execute(
            "select key, address from sessions where client = ? and account = ? "
            "and project = ? and last_seen > ? and last_seen >= ? order by last_seen desc",
            (client, account, project, seen, self._expiry_cutoff(now)),
        ).fetchall()
        reachable = self._may_reach(sender.prefix, _prefix(client, account), project)
        newer = [addr for k, addr in rows if reachable and k not in (key, sender.key)]
        mine = conn.execute("select address from sessions where key = ?", (sender.key,)).fetchone()
        alternatives = [a for a in dict.fromkeys([successor, *newer]) if a and a != mine[0]]
        marks = _marks(left, successor)
        return {"to": address, "idle_minutes": idle, **marks, "alternatives": alternatives}

    def _group(
        self, conn: sqlite3.Connection, sender: Identity, project: str, now: datetime
    ) -> list[tuple[str, str]]:
        """Sessions of ``project`` seen recently, not ephemeral, not the sender, reachable."""
        if not project:
            raise invalid("project: needs a project name. Use project:<name>.")
        rows = conn.execute(
            "select key, client, account, address from sessions "
            "where project = ? and ephemeral = 0 and last_seen >= ? order by address",
            (project, self._expiry_cutoff(now)),
        ).fetchall()
        return [
            (key, address)
            for key, client, account, address in rows
            if key != sender.key
            and self._may_reach(sender.prefix, _prefix(client, account), project)
        ]

    # -- reading ------------------------------------------------------------------------

    def notify(self, who: Identity) -> Notice | None:
        """Hook entry point: touch ``who`` and move its ``pending`` deliveries to ``notified``.

        Returns what was found (once: the next call finds nothing) or ``None``.
        """

        def work(conn: sqlite3.Connection, now: datetime) -> Notice | None:
            address = _touch(conn, who, now)
            rows = conn.execute(
                _DELIVERY_SELECT.replace("in ('pending', 'notified')", "= 'pending'")
                + "order by m.id",
                (who.key, self._expiry_cutoff(now)),
            ).fetchall()
            if not rows:
                return None
            conn.executemany(
                "update deliveries set state = 'notified', notified_at = ? "
                "where message_id = ? and session_key = ? and state = 'pending'",
                [(now.isoformat(), row[0], who.key) for row in rows],
            )
            senders = tuple(dict.fromkeys(row[1] for row in rows))
            return Notice(address, len(rows), sum(row[2] for row in rows), senders)

        return self._write(work)

    def inbox(self, who: Identity, max_chars: int | None = None) -> list[dict[str, Any]]:
        """Unexpired ``pending``/``notified`` deliveries, urgent first, bodies included.

        They become ``read``. Items: ``id``, ``from``, ``to``, ``thread``, ``urgent``,
        ``body``, ``created``. With ``max_chars``, only the first ones whose bodies and
        senders (plus ``ITEM_CHARS`` each) fit, at least one: the rest stay as they were
        (``unread`` counts them), so an answer cut later never loses a message.
        """

        def work(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
            _touch(conn, who, now)
            rows = conn.execute(
                _DELIVERY_SELECT + "order by m.urgent desc, m.id",
                (who.key, self._expiry_cutoff(now)),
            ).fetchall()
            rows = _fitting(rows, max_chars)
            conn.executemany(
                "update deliveries set state = 'read', read_at = ? "
                "where message_id = ? and session_key = ?",
                [(now.isoformat(), row[0], who.key) for row in rows],
            )
            return [_item(row) for row in rows]

        return self._write(work)

    def unread(self, who: Identity) -> int:
        """How many unexpired ``pending``/``notified`` deliveries ``who`` has (read-only)."""

        def work(conn: sqlite3.Connection, now: datetime) -> int:
            # _DELIVERY_SELECT is a constant of this module; the values go with ?
            query = "select count(*) from (" + _DELIVERY_SELECT + ")"  # nosec B608
            return conn.execute(query, (who.key, self._expiry_cutoff(now))).fetchone()[0]

        return self._read(work)

    def done(self, who: Identity, ids: list[int]) -> list[int]:
        """Mark ``ids`` as attended for ``who``; returns the ids that changed."""
        return self._write(lambda conn, now: _finish(conn, who.key, ids, now.isoformat()))

    def remind(self, who: Identity, max_chars: int | None = None) -> list[dict[str, Any]]:
        """The unexpired urgent deliveries of ``who`` still worth a reminder.

        Those ``notified`` or ``read`` with fewer than ``MAX_REMINDERS``, as ``inbox``
        items. With ``max_chars``, only the first ones that fit (at least one), and only
        those count one more reminder. ``[]`` means nothing to remind.
        """

        def work(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
            rows = _fitting(_reminder_rows(conn, who, self._expiry_cutoff(now)), max_chars)
            conn.executemany(
                "update deliveries set reminders = reminders + 1 "
                "where message_id = ? and session_key = ?",
                [(row[0], who.key) for row in rows],
            )
            return [_item(row) for row in rows]

        return self._write(work)

    def sent(self, who: Identity) -> list[dict[str, Any]]:
        """The ``MAX_LISTED`` latest messages ``who`` sent, with the state of each delivery.

        Items: ``id``, ``to``, ``thread``, ``urgent``, ``body``, ``created`` and
        ``deliveries`` (``[{"to": address, "state": ...}]``). ``expired`` is computed. An open
        delivery (``pending``/``notified``) to a replaced session adds ``replaced_by``.
        """

        def work(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
            address = _touch(conn, who, now)
            messages = conn.execute(
                "select id, recipient, thread, urgent, body, created from messages "
                "where sender = ? order by id desc limit ?",
                (address, MAX_LISTED),
            ).fetchall()
            return [
                {
                    "id": id_,
                    "to": recipient,
                    "thread": thread,
                    "urgent": bool(urgent),
                    "body": body,
                    "created": created,
                    "deliveries": self._delivery_states(conn, who, (id_, created), now),
                }
                for id_, recipient, thread, urgent, body, created in messages
            ]

        return self._write(work)

    def _delivery_states(
        self, conn: sqlite3.Connection, who: Identity, message: tuple[int, str], now: datetime
    ) -> list[dict[str, str]]:
        """The deliveries of ``message`` (its id and creation stamp) as ``sent`` shows them."""
        message_id, created = message
        past_expiry = created < self._expiry_cutoff(now)
        rows = conn.execute(
            "select s.address, d.state, s.replaced_by from deliveries d "
            "join sessions s on s.key = d.session_key where d.message_id = ? order by s.address",
            (message_id,),
        ).fetchall()
        states = []
        for address, state, replaced in rows:
            if state not in OPEN_STATES:
                states.append({"to": address, "state": state})
            elif past_expiry:
                states.append({"to": address, "state": "expired"})
            else:
                successor = self._successor(conn, who, replaced, now)
                states.append({"to": address, "state": state, **_marks(None, successor)})
        return states

    def _expiry_cutoff(self, now: datetime) -> str:
        return (now - timedelta(hours=self.config.expire_hours)).isoformat()

    # -- anti-loop budget ---------------------------------------------------------------

    def reset_budget(self, who: Identity) -> None:
        """A human prompt arrived: zero ``sends`` and ``agent_turns``."""

        def work(conn: sqlite3.Connection, now: datetime) -> None:
            _touch(conn, who, now)
            conn.execute(
                "insert into budget(session_key, sends, agent_turns) values (?, 0, 0) "
                "on conflict(session_key) do update set sends = 0, agent_turns = 0",
                (who.key,),
            )

        self._write(work)

    def count_agent_turn(self, who: Identity) -> int:
        """Count one agent turn since the last human prompt; returns the new total."""

        def work(conn: sqlite3.Connection, now: datetime) -> int:
            _touch(conn, who, now)
            conn.execute(
                "insert into budget(session_key, agent_turns) values (?, 1) "
                "on conflict(session_key) do update set agent_turns = agent_turns + 1",
                (who.key,),
            )
            return conn.execute(
                "select agent_turns from budget where session_key = ?", (who.key,)
            ).fetchone()[0]

        return self._write(work)


def _check_body(body: str) -> None:
    if not isinstance(body, str) or not body.strip():
        raise invalid("body is empty. Write the message.")
    if len(body) > MAX_BODY:
        raise invalid(f"body has {len(body)} characters (max {MAX_BODY}). Shorten it.")
    found = find_secrets(body)
    if found:
        raise invalid(
            f"body looks like a secret ({found}). Remove it and say where it is stored instead."
        )


def _check_identity(who: Identity) -> None:
    for field, value in (("session_id", who.session_id), ("project", who.project)):
        _require(bool(value), f"{field} is empty. This client does not identify its session.")
    _require(who.client in CLIENTS, f"client {who.client!r} is unknown. Use claude, agy, copilot.")
    _require(
        "|" not in who.account + who.session_id,
        "account and session_id cannot contain '|'. Use the id the client gives.",
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise invalid(message)


def _check_route(route: Route) -> None:
    _require(
        (route.to is None) != (route.reply_to is None),
        "send needs exactly one of to and reply_to. Pass one of them.",
    )


def _thread_and_target(
    conn: sqlite3.Connection, sender: Identity, route: Route
) -> tuple[int | None, str]:
    """``(thread, target)``: a reply continues the original's thread to its sender."""
    if route.reply_to is None:
        return None, route.to or ""
    return _reply_target(conn, sender, route.reply_to)


def _store_message(
    conn: sqlite3.Connection, message: tuple[Any, ...], recipient_keys: list[str]
) -> int:
    """Insert the message (a new thread when ``thread`` is None) and one delivery per key."""
    cursor = conn.execute(
        "insert into messages(sender, recipient, thread, urgent, body, created) "
        "values (?, ?, ?, ?, ?, ?)",
        message,
    )
    message_id = int(cursor.lastrowid or 0)
    if message[2] is None:
        conn.execute("update messages set thread = id where id = ?", (message_id,))
    conn.executemany(
        "insert into deliveries(message_id, session_key, state) values (?, ?, 'pending')",
        [(message_id, key) for key in recipient_keys],
    )
    return message_id


def _touch(conn: sqlite3.Connection, who: Identity, now: datetime) -> str:
    """Insert or refresh the session row (inside a transaction); returns its address."""
    _check_identity(who)
    stamp = now.isoformat()
    row = conn.execute(
        "select address from sessions where key = ?", (who.key,)
    ).fetchone()
    if row is not None:
        # The address stays: messages already sent carry it. Only the project changes.
        # A session that comes back (it left, or was replaced and resumed) is itself again.
        conn.execute(
            "update sessions set project = ?, last_seen = ?, ephemeral = ?, left_at = null, "
            "replaced_by = null where key = ?",
            (who.project, stamp, int(who.ephemeral), who.key),
        )
        return row[0]
    address = _new_address(conn, who)
    conn.execute(
        "insert into sessions(key, client, account, project, session_id, address, "
        "first_seen, last_seen, ephemeral) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            who.key,
            who.client,
            who.account,
            who.project,
            who.session_id,
            address,
            stamp,
            stamp,
            int(who.ephemeral),
        ),
    )
    _link_same_session(conn, who, address)
    return address


def _link_same_session(conn: sqlite3.Connection, who: Identity, address: str) -> None:
    # claude-take keeps the session id in the new account; client or project are no sign.
    if who.client != "claude":
        return
    conn.execute(
        "update sessions set replaced_by = ? where client = 'claude' and session_id = ? "
        "and key != ? and replaced_by is null",
        (address, who.session_id, who.key),
    )


def _new_address(conn: sqlite3.Connection, who: Identity) -> str:
    """``<prefix>.<project>.<id>``: the shortest hex prefix (>= 4) of the key's hash that no
    other session uses."""
    digest = hashlib.sha256(who.key.encode("utf-8")).hexdigest()
    for length in range(MIN_ID_LENGTH, len(digest)):
        address = f"{who.prefix}.{who.project}.{digest[:length]}"
        taken = conn.execute(
            "select 1 from sessions where address = ? and key != ?", (address, who.key)
        ).fetchone()
        if taken is None:
            return address
    return f"{who.prefix}.{who.project}.{digest}"


def _reply_target(conn: sqlite3.Connection, who: Identity, message_id: int) -> tuple[int, str]:
    """``(thread, sender address)`` of a message delivered to ``who``."""
    row = conn.execute(
        "select m.thread, m.sender from messages m join deliveries d on d.message_id = m.id "
        "where m.id = ? and d.session_key = ?",
        (message_id, who.key),
    ).fetchone()
    if row is None:
        raise EpistemeError(
            NOT_FOUND,
            f"message {message_id} was not sent to you. Use an id from messages(action='inbox').",
        )
    return row[0] or message_id, row[1]


def _finish(conn: sqlite3.Connection, key: str, ids: list[int], stamp: str) -> list[int]:
    changed = []
    for message_id in ids:
        cursor = conn.execute(
            "update deliveries set state = 'done', done_at = ? "
            "where message_id = ? and session_key = ? and state != 'done'",
            (stamp, message_id, key),
        )
        if cursor.rowcount:
            changed.append(message_id)
    return changed


def _item(row: Any) -> dict[str, Any]:
    """A ``_DELIVERY_SELECT`` row as an ``inbox`` item."""
    id_, sender, urgent, recipient, thread, body, created = row
    return {
        "id": id_,
        "from": sender,
        "to": recipient,
        "thread": thread,
        "urgent": bool(urgent),
        "body": body,
        "created": created,
    }


def _reminder_rows(conn: sqlite3.Connection, who: Identity, cutoff: str) -> list[Any]:
    """Open urgent deliveries of ``who`` below ``MAX_REMINDERS``, oldest first."""
    return conn.execute(
        "select m.id, m.sender, m.urgent, m.recipient, m.thread, m.body, m.created "
        "from deliveries d join messages m on m.id = d.message_id "
        "where d.session_key = ? and d.state in ('notified', 'read') and d.reminders < ? "
        "and m.urgent = 1 and m.created >= ? order by m.id",
        (who.key, MAX_REMINDERS, cutoff),
    ).fetchall()


def _fitting(rows: list[Any], max_chars: int | None) -> list[Any]:
    """The first ``_DELIVERY_SELECT`` rows that fit in ``max_chars`` (at least one)."""
    if max_chars is None:
        return rows
    kept: list[Any] = []
    used = 0
    for row in rows:
        used += len(row[5]) + len(row[1]) + ITEM_CHARS
        if kept and used > max_chars:
            break
        kept.append(row)
    return kept


def _worth_warning(idle: int, left: str | None, successor: str | None) -> bool:
    """A recipient gets a warning when idle long enough, gone or replaced."""
    return idle >= IDLE_MINUTES or bool(left) or bool(successor)


def _marks(left: str | None, successor: str | None) -> dict[str, Any]:
    """The optional marks of a session: ``left`` and ``replaced_by``."""
    marks: dict[str, Any] = {"left": True} if left else {}
    if successor:
        marks["replaced_by"] = successor
    return marks
