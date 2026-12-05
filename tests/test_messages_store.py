"""Message store: two sessions over one vault (``tmp_path``), no server involved."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from episteme.errors import INVALID_ARGUMENT, NOT_FOUND, EpistemeError
from episteme.messages import (
    MAX_BODY,
    MAX_REMINDERS,
    MAX_SENDS,
    Identity,
    Route,
    Store,
    parse_address,
)
from episteme.vault import Messages


def _store(tmp_path: Path, **config: object) -> Store:
    return Store(tmp_path, Messages(enabled=True, **config))  # type: ignore[arg-type]


def _who(account: str, session: str = "s1", project: str = "episteme", **extra: bool) -> Identity:
    return Identity("claude", account, session, project, **extra)


def _send(store: Store, who: Identity, body: str, **route: Any) -> dict[str, Any]:
    return store.send(who, body, Route(**route))


def _hours_ago(hours: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


def _db(store: Store) -> sqlite3.Connection:
    return sqlite3.connect(store.db_path)


def _code(exc: pytest.ExceptionInfo[EpistemeError]) -> str:
    return exc.value.code


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Store, Identity, Identity]:
    """Store plus sessions A (proton) and B (gmail), both registered."""
    store = _store(tmp_path)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    store.touch(a)
    store.touch(b)
    return store, a, b


def _address(store: Store, who: Identity) -> str:
    return store.touch(who)


def test_urgent_message_travels_from_a_to_b_and_back(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair

    sent = _send(store, a, "check the lockfile", to=_address(store, b), urgent=True)
    notice = store.notify(b)
    again = store.notify(b)
    inbox = store.inbox(b)
    reply = _send(store, b, "done, it was stale", reply_to=sent["id"])
    reply_inbox = store.inbox(a)
    listing = store.sent(a)

    assert sent["recipients"] == [_address(store, b)]
    assert notice is not None
    assert (notice.count, notice.urgent, notice.senders) == (1, 1, (_address(store, a),))
    assert again is None
    assert [m["body"] for m in inbox] == ["check the lockfile"]
    assert inbox[0]["urgent"] is True
    assert reply["recipients"] == [_address(store, a)]
    assert reply_inbox[0]["thread"] == sent["id"]
    assert listing[0]["deliveries"] == [{"to": _address(store, b), "state": "done"}]
    assert store.inbox(b) == []


def test_address_is_prefix_project_and_a_short_hex_id(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, _ = pair

    parsed = parse_address(_address(store, a))

    assert parsed.prefix == "claude-proton"
    assert parsed.project == "episteme"
    assert len(parsed.id) >= 4
    assert int(parsed.id, 16) >= 0


def test_address_id_grows_when_a_shorter_one_is_taken(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = _who("proton", "sa")
    other = _who("proton", "sb")
    store.touch(first)
    with _db(store) as conn:
        conn.execute(
            "update sessions set address = ? where key = ?",
            (_clash(other), first.key),
        )

    address = store.touch(other)

    assert len(parse_address(address).id) == 5


def _clash(who: Identity) -> str:
    """The 4-char address ``who`` would get, to occupy it with another session."""
    import hashlib

    digest = hashlib.sha256(who.key.encode("utf-8")).hexdigest()
    return f"{who.prefix}.{who.project}.{digest[:4]}"


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("claude-proton.episteme.a3f9", ("claude-proton", "episteme", "a3f9")),
        ("agy.my.dotted.project.00ff", ("agy", "my.dotted.project", "00ff")),
        ("copilot.x.abcd", ("copilot", "x", "abcd")),
    ],
)
def test_parse_address_reads_from_both_ends(text: str, parts: tuple[str, str, str]) -> None:
    assert tuple(parse_address(text)) == parts


@pytest.mark.parametrize("text", ["", "agy", "agy.x", "bogus.x.abcd", "claude-.x.abcd", "agy..ab"])
def test_parse_address_rejects_bad_shapes(text: str) -> None:
    with pytest.raises(EpistemeError) as exc:
        parse_address(text)

    assert _code(exc) == INVALID_ARGUMENT


def test_isolated_client_only_talks_to_itself_in_both_directions(tmp_path: Path) -> None:
    store = _store(tmp_path, isolated=("claude-work",))
    work1, work2 = _who("work", "w1"), _who("work", "w2")
    proton = _who("proton", "p1")
    for who in (work1, work2, proton):
        store.touch(who)

    outwards = pytest.raises(EpistemeError)
    with outwards as out:
        _send(store, work1, "hi", to=store.touch(proton))
    with pytest.raises(EpistemeError) as into:
        _send(store, proton, "hi", to=store.touch(work1))
    ok = _send(store, work1, "hi", to=store.touch(work2))

    assert _code(out) == INVALID_ARGUMENT
    assert _code(into) == INVALID_ARGUMENT
    assert ok["recipients"] == [store.touch(work2)]
    assert [s["address"] for s in store.who(work1)] == [store.touch(work2)]


def test_projects_filter_limits_destinations(tmp_path: Path) -> None:
    store = _store(tmp_path, projects=("episteme",))
    a = _who("proton", "sa")
    elsewhere = _who("gmail", "sb", project="other")
    store.touch(a)

    store.touch(elsewhere)

    with pytest.raises(EpistemeError) as exc:
        _send(store, a, "hi", to=store.touch(elsewhere))
    assert _code(exc) == INVALID_ARGUMENT
    assert store.who(a) == []


def test_group_fans_out_skipping_sender_ephemeral_and_other_projects(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b, c = _who("proton", "sa"), _who("gmail", "sb"), _who("work", "sc")
    ephemeral = Identity("agy", "", "se", "episteme", ephemeral=True)
    other_project = _who("gmail2", "sd", project="other")
    for who in (a, b, c, ephemeral, other_project):
        store.touch(who)

    sent = _send(store, a, "heads up", to="project:episteme")

    assert sorted(sent["recipients"]) == sorted([store.touch(b), store.touch(c)])
    assert store.notify(b) is not None
    assert store.notify(ephemeral) is None
    assert store.notify(other_project) is None
    assert store.sent(a)[0]["to"] == "project:episteme"


def test_group_with_nobody_to_reach_is_invalid(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, _ = pair

    with pytest.raises(EpistemeError) as exc:
        _send(store, a, "anyone?", to="project:nowhere")

    assert _code(exc) == INVALID_ARGUMENT


def test_unknown_address_and_unknown_reply_are_not_found(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, _ = pair

    with pytest.raises(EpistemeError) as unknown:
        _send(store, a, "hi", to="agy.episteme.ffff")
    with pytest.raises(EpistemeError) as reply:
        _send(store, a, "hi", reply_to=999)

    assert _code(unknown) == NOT_FOUND
    assert _code(reply) == NOT_FOUND


def test_send_needs_exactly_one_target(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, b = pair

    with pytest.raises(EpistemeError, match="exactly one"):
        _send(store, a, "hi")
    with pytest.raises(EpistemeError, match="exactly one"):
        _send(store, a, "hi", to=store.touch(b), reply_to=1)


def test_cannot_send_to_yourself(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, _ = pair

    with pytest.raises(EpistemeError, match="yourself"):
        _send(store, a, "hi", to=store.touch(a))


def test_eleventh_send_since_the_last_human_prompt_is_refused(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    for _ in range(MAX_SENDS):
        _send(store, a, "ping", to=store.touch(b))

    with pytest.raises(EpistemeError, match="budget for this turn spent"):
        _send(store, a, "ping", to=store.touch(b))
    store.reset_budget(a)
    _send(store, a, "ping", to=store.touch(b))

    assert len(store.inbox(b)) == MAX_SENDS + 1


def test_agent_turns_count_up_and_reset(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, _ = pair

    turns = [store.count_agent_turn(a) for _ in range(3)]
    store.reset_budget(a)

    assert turns == [1, 2, 3]
    assert store.count_agent_turn(a) == 1


@pytest.mark.parametrize(
    "body",
    ["", "   ", "x" * (MAX_BODY + 1), "token ghp_" + "a" * 36],
)
def test_bad_bodies_are_refused(pair: tuple[Store, Identity, Identity], body: str) -> None:
    store, a, b = pair

    with pytest.raises(EpistemeError) as exc:
        _send(store, a, body, to=store.touch(b))

    assert _code(exc) == INVALID_ARGUMENT
    assert store.inbox(b) == []


def test_body_at_the_limit_is_accepted(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, b = pair

    _send(store, a, "x" * MAX_BODY, to=store.touch(b))

    assert len(store.inbox(b)[0]["body"]) == MAX_BODY


def test_unread_delivery_expires_and_sender_sees_it(tmp_path: Path) -> None:
    store = _store(tmp_path, expire_hours=2)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    store.touch(a)
    sent = _send(store, a, "old news", to=store.touch(b))
    with _db(store) as conn:
        conn.execute("update messages set created = ?", (_hours_ago(3),))

    inbox = store.inbox(b)
    listing = store.sent(a)

    assert inbox == []
    assert store.notify(b) is None
    assert listing[0]["id"] == sent["id"]
    assert listing[0]["deliveries"][0]["state"] == "expired"


def test_read_delivery_does_not_expire(tmp_path: Path) -> None:
    store = _store(tmp_path, expire_hours=2)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    store.touch(a)
    _send(store, a, "read me", to=store.touch(b))
    store.inbox(b)
    with _db(store) as conn:
        conn.execute("update messages set created = ?", (_hours_ago(3),))

    assert store.sent(a)[0]["deliveries"][0]["state"] == "read"


def test_who_lists_only_recently_seen_sessions(tmp_path: Path) -> None:
    store = _store(tmp_path, expire_hours=2)
    a, b, stale = _who("proton", "sa"), _who("gmail", "sb"), _who("work", "sc")
    for who in (a, b, stale):
        store.touch(who)
    with _db(store) as conn:
        conn.execute("update sessions set last_seen = ? where key = ?", (_hours_ago(3), stale.key))

    listed = store.who(a)
    in_project = store.who(a, project="elsewhere")

    assert [s["address"] for s in listed] == [store.touch(b)]
    assert in_project == []


def test_inbox_puts_urgent_first_and_done_marks_them(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    first = _send(store, a, "later", to=store.touch(b))
    second = _send(store, a, "now", to=store.touch(b), urgent=True)

    inbox = store.inbox(b)
    changed = store.done(b, [first["id"], second["id"], 999])
    unchanged = store.done(b, [first["id"]])

    assert [m["body"] for m in inbox] == ["now", "later"]
    assert changed == [first["id"], second["id"]]
    assert unchanged == []
    assert [d["state"] for d in store.sent(a)[0]["deliveries"]] == ["done"]


def test_remind_touches_open_urgent_deliveries_at_most_twice(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    sent = _send(store, a, "now", to=store.touch(b), urgent=True)
    _send(store, a, "later", to=store.touch(b))

    before_notice = store.remind(b)
    store.notify(b)
    counts = [store.remind(b) for _ in range(MAX_REMINDERS + 1)]
    store.done(b, [sent["id"]])

    assert before_notice == []
    assert [[m["body"] for m in items] for items in counts] == [["now"], ["now"], []]
    assert store.remind(b) == []


def test_expired_urgent_delivery_is_not_reminded(tmp_path: Path) -> None:
    store = _store(tmp_path, expire_hours=2)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    store.touch(a)
    _send(store, a, "now", to=store.touch(b), urgent=True)
    store.inbox(b)
    with _db(store) as conn:
        conn.execute("update messages set created = ?", (_hours_ago(3),))

    assert store.remind(b) == []


def test_remind_counts_only_what_fits(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, b = pair
    address = store.touch(b)
    first = _send(store, a, "one", to=address, urgent=True)
    _send(store, a, "two", to=address, urgent=True)
    store.notify(b)

    cut = store.remind(b, max_chars=1)
    full = store.remind(b)
    again = store.remind(b)

    assert [m["id"] for m in cut] == [first["id"]]
    assert [m["body"] for m in full] == ["one", "two"]
    assert [m["body"] for m in again] == ["two"]


def test_two_stores_on_one_vault_share_messages(tmp_path: Path) -> None:
    first, second = _store(tmp_path), _store(tmp_path)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    first.touch(a)
    second.touch(b)

    _send(first, a, "across processes", to=second.touch(b))

    assert second.inbox(b)[0]["body"] == "across processes"


def test_schema_is_versioned_and_incremental_vacuum(tmp_path: Path) -> None:
    store = _store(tmp_path)

    store.touch(_who("proton"))

    with _db(store) as conn:
        assert conn.execute("pragma user_version").fetchone()[0] == 3
        assert conn.execute("pragma auto_vacuum").fetchone()[0] == 2
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"sessions", "messages", "deliveries", "waiters", "budget"} <= tables


def test_old_rows_are_pruned_once_per_process(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    store.touch(a)
    _send(store, a, "ancient", to=store.touch(b))
    store.close()
    old = _hours_ago(24 * 91)
    with _db(store) as conn:
        conn.execute("update messages set created = ?", (old,))
        conn.execute("update sessions set last_seen = ? where key = ?", (old, b.key))

    fresh = _store(tmp_path)
    fresh.touch(a)

    with _db(store) as conn:
        counts = [
            conn.execute(f"select count(*) from {t}").fetchone()[0]  # nosec B608
            for t in ("messages", "deliveries")
        ]
        keys = [r[0] for r in conn.execute("select key from sessions")]
    assert counts == [0, 0]
    assert keys == [a.key]


def test_session_without_identity_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)

    with pytest.raises(EpistemeError, match="session_id is empty"):
        store.touch(_who("proton", ""))


def test_address_stays_when_the_session_changes_project(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    sent = _send(store, a, "before", to=store.touch(b))
    moved = Identity(a.client, a.account, a.session_id, "other")

    address = store.touch(moved)

    assert address == store.touch(a)
    assert [m["id"] for m in store.sent(moved)] == [sent["id"]]


def test_pipe_in_the_session_id_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)

    with pytest.raises(EpistemeError, match="cannot contain"):
        store.touch(_who("proton", "a|b"))


def test_inbox_reads_only_what_fits_and_leaves_the_rest_unread(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    for i in range(3):
        _send(store, a, f"m{i} " + "x" * 3000, to=_address(store, b))

    first = store.inbox(b, max_chars=7000)
    left = store.unread(b)
    rest = store.inbox(b)

    assert [m["body"][:2] for m in first] == ["m0", "m1"]
    assert left == 1
    assert [m["body"][:2] for m in rest] == ["m2"]
    assert store.unread(b) == 0


def test_inbox_always_reads_one_message_even_past_the_limit(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    _send(store, a, "y" * MAX_BODY, to=_address(store, b))

    assert len(store.inbox(b, max_chars=10)) == 1


def _idle(store: Store, who: Identity, hours: float) -> None:
    with _db(store) as conn:
        sql = "update sessions set last_seen = ? where key = ?"
        conn.execute(sql, (_hours_ago(hours), who.key))


def _lease(store: Store, who: Identity, hours: float) -> None:
    with _db(store) as conn:
        conn.execute(
            "insert or replace into waiters values (?, 't', ?)", (who.key, _hours_ago(hours))
        )


def test_send_warns_about_an_idle_recipient_and_names_newer_sessions(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b = _who("proton", "sa"), _who("gmail", "sb")
    newer, other_account = _who("gmail", "sn"), _who("work", "sw")
    other_project, older = _who("gmail", "sp", project="else"), _who("gmail", "so")
    for who in (a, b, newer, other_account, other_project, older):
        store.touch(who)
    _idle(store, older, 2)
    _idle(store, b, 1)

    result = _send(store, a, "hi", to=_address_of(store, b))

    [warning] = result["warnings"]
    assert warning["to"] == _address_of(store, b)
    assert 59 <= warning["idle_minutes"] <= 61
    assert warning["alternatives"] == [_address_of(store, newer)]
    assert result["recipients"] == [warning["to"]]


def _address_of(store: Store, who: Identity) -> str:
    with _db(store) as conn:
        return conn.execute("select address from sessions where key = ?", (who.key,)).fetchone()[0]


@pytest.mark.parametrize(
    ("idle_hours", "lease_hours", "warned"),
    [(5 / 60, None, False), (1, 0.5, False), (5, 4, True), (1, None, True)],
)
def test_send_warns_only_when_idle_and_without_a_live_waiter(
    pair: tuple[Store, Identity, Identity],
    idle_hours: float,
    lease_hours: float | None,
    warned: bool,
) -> None:
    store, a, b = pair
    _idle(store, b, idle_hours)
    if lease_hours is not None:
        _lease(store, b, lease_hours)

    result = _send(store, a, "hi", to=_address_of(store, b))

    assert ("warnings" in result) is warned


def test_send_to_a_project_never_warns(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, b = pair
    _idle(store, b, 1)

    result = _send(store, a, "hi", to="project:episteme")

    assert "warnings" not in result


def test_who_reports_idle_minutes(pair: tuple[Store, Identity, Identity]) -> None:
    store, a, b = pair
    _idle(store, b, 1)

    [row] = store.who(a)

    assert 59 <= row["idle_minutes"] <= 61


def _leave(store: Store, who: Identity) -> None:
    with _db(store) as conn:
        conn.execute("update sessions set left_at = ? where key = ?", (_hours_ago(0), who.key))


def test_who_marks_only_the_sessions_that_left(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b, c = _who("proton", "sa"), _who("gmail", "sb"), _who("work", "sc")
    for who in (a, b, c):
        store.touch(who)
    _leave(store, b)

    rows = {row["address"]: row for row in store.who(a)}

    assert rows[_address_of(store, b)]["left"] is True
    assert "left" not in rows[_address_of(store, c)]
    assert "idle_minutes" in rows[_address_of(store, b)]


def test_send_warns_about_a_recipient_that_left_even_when_recent(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b, newer = _who("proton", "sa"), _who("gmail", "sb"), _who("gmail", "sn")
    for who in (a, b, newer):
        store.touch(who)
    _idle(store, b, 0.1)
    _leave(store, b)

    result = _send(store, a, "hi", to=_address_of(store, b))

    [warning] = result["warnings"]
    assert warning["left"] is True and warning["idle_minutes"] < 30
    assert warning["alternatives"] == [_address_of(store, newer)]
    assert result["recipients"] == [warning["to"]]


def test_a_session_that_comes_back_is_no_longer_marked(
    pair: tuple[Store, Identity, Identity],
) -> None:
    store, a, b = pair
    _leave(store, b)

    store.touch(b)

    assert "left" not in store.who(a)[0]
    assert "warnings" not in _send(store, a, "hi", to=_address_of(store, b))


def test_left_at_migration_keeps_the_rows_of_a_version_1_base(tmp_path: Path) -> None:
    from episteme.messages import store as store_module

    path = tmp_path / ".index" / "messages.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(store_module._MIGRATIONS[0])
        conn.execute("pragma user_version = 1")
        seen = _hours_ago(0)
        conn.execute(
            "insert into sessions values ('k', 'claude', 'x', 'episteme', 's', "
            "'claude-x.episteme.abcd', ?, ?, 0)",
            (seen, seen),
        )
        conn.commit()
    store = _store(tmp_path)

    store.touch(_who("proton"))

    with closing(_db(store)) as conn:
        assert conn.execute("pragma user_version").fetchone()[0] == 3
        row = conn.execute("select address, left_at from sessions where key = 'k'").fetchone()
    assert row == ("claude-x.episteme.abcd", None)


def test_left_at_migration_already_applied_by_another_server_is_tolerated(
    tmp_path: Path,
) -> None:
    from episteme.messages import store as store_module

    path = tmp_path / ".index" / "messages.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(store_module._MIGRATIONS[0])
        conn.executescript(store_module._MIGRATIONS[1])
        conn.execute("pragma user_version = 1")
        conn.commit()
    store = _store(tmp_path)

    store.touch(_who("proton"))

    with closing(_db(store)) as conn:
        assert conn.execute("pragma user_version").fetchone()[0] == 3


def _replaced_by(store: Store, who: Identity) -> str | None:
    with closing(_db(store)) as conn:
        sql = "select replaced_by from sessions where key = ?"
        return conn.execute(sql, (who.key,)).fetchone()[0]


def test_same_session_in_another_claude_account_replaces_the_old_one(tmp_path: Path) -> None:
    store = _store(tmp_path)
    old, other = _who("proton", "s1"), _who("work", "s2")
    store.touch(old)
    store.touch(other)

    new = store.touch(_who("gmail", "s1"))

    assert _replaced_by(store, old) == new
    assert _replaced_by(store, other) is None
    assert _replaced_by(store, _who("gmail", "s1")) is None


def test_a_later_account_does_not_overwrite_a_replacement(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first, second, third = _who("proton", "s1"), _who("gmail", "s1"), _who("work", "s1")
    store.touch(first)
    second_address = store.touch(second)

    third_address = store.touch(third)

    assert _replaced_by(store, first) == second_address
    assert _replaced_by(store, second) == third_address


def test_a_chain_of_replacements_points_to_the_last_session(tmp_path: Path) -> None:
    store = _store(tmp_path)
    sender = Identity("agy", "", "sa", "episteme")
    first, second, third = _who("proton", "s1"), _who("gmail", "s1"), _who("work", "s1")
    for who in (sender, first, second, third):
        store.touch(who)

    result = _send(store, sender, "hi", to=_address_of(store, first))
    rows = {row["address"]: row for row in store.who(sender)}

    assert result["warnings"][0]["replaced_by"] == _address_of(store, third)
    assert rows[_address_of(store, first)]["replaced_by"] == _address_of(store, third)


def test_a_replaced_session_that_comes_back_is_no_longer_marked(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, old, new = _who("work", "sa"), _who("proton", "s1"), _who("proton", "s2")
    for who in (a, old, new):
        store.touch(who)
    store.replace(old, new)

    store.touch(old)

    assert _replaced_by(store, old) is None
    assert "warnings" not in _send(store, a, "hi", to=_address_of(store, old))


def test_an_expired_successor_is_not_named(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, old, new = _who("work", "sa"), _who("proton", "s1"), _who("proton", "s2")
    for who in (a, old, new):
        store.touch(who)
    store.replace(old, new)
    _idle(store, new, 24 * 30)

    rows = {row["address"]: row for row in store.who(a)}

    assert "replaced_by" not in rows[_address_of(store, old)]


def test_another_client_with_the_same_session_id_replaces_nothing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    old = _who("proton", "s1")
    store.touch(old)

    store.touch(Identity("copilot", "", "s1", "episteme"))

    assert _replaced_by(store, old) is None


def test_replace_links_the_old_session_to_the_new_one(tmp_path: Path) -> None:
    store = _store(tmp_path)
    old, new, newest = _who("proton", "s1"), _who("proton", "s2"), _who("proton", "s3")
    store.touch(old)
    new_address = store.touch(new)
    store.touch(newest)

    store.replace(old, new)
    store.replace(old, newest)

    assert _replaced_by(store, old) == new_address


def test_replace_does_nothing_when_a_session_is_missing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    old, new = _who("proton", "s1"), _who("proton", "s2")
    store.touch(old)

    store.replace(old, new)
    store.replace(new, old)

    assert _replaced_by(store, old) is None
    with closing(_db(store)) as conn:
        assert conn.execute("select count(*) from sessions").fetchone()[0] == 1


def test_send_to_a_replaced_session_points_to_its_successor(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, old, new = _who("work", "sa"), _who("proton", "s1"), _who("proton", "s2")
    newest = _who("proton", "s3")
    for who in (a, old, new, newest):
        store.touch(who)
    store.replace(old, new)

    result = _send(store, a, "hi", to=_address_of(store, old))

    [warning] = result["warnings"]
    assert warning["to"] == _address_of(store, old)
    assert warning["replaced_by"] == _address_of(store, new)
    assert warning["idle_minutes"] < 30 and "left" not in warning
    assert warning["alternatives"] == [_address_of(store, new), _address_of(store, newest)]
    assert result["recipients"] == [warning["to"]]


def test_who_and_sent_show_the_successor_of_a_replaced_session(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, old, new = _who("work", "sa"), _who("proton", "s1"), _who("proton", "s2")
    for who in (a, old, new):
        store.touch(who)
    first = _send(store, a, "read this", to=_address_of(store, old))
    store.inbox(old)
    second = _send(store, a, "open", to=_address_of(store, old))
    store.replace(old, new)

    rows = {row["address"]: row for row in store.who(a)}
    sent = {m["id"]: m["deliveries"] for m in store.sent(a)}

    assert rows[_address_of(store, old)]["replaced_by"] == _address_of(store, new)
    assert "replaced_by" not in rows[_address_of(store, new)]
    assert sent[second["id"]] == [
        {"to": _address_of(store, old), "state": "pending", "replaced_by": _address_of(store, new)}
    ]
    assert sent[first["id"]] == [{"to": _address_of(store, old), "state": "read"}]


def test_replaced_by_migration_keeps_the_rows_of_a_version_2_base(tmp_path: Path) -> None:
    from episteme.messages import store as store_module

    path = tmp_path / ".index" / "messages.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn:
        for script in store_module._MIGRATIONS[:2]:
            conn.executescript(script)
        conn.execute("pragma user_version = 2")
        seen = _hours_ago(0)
        conn.execute(
            "insert into sessions values ('k', 'claude', 'x', 'episteme', 's', "
            "'claude-x.episteme.abcd', ?, ?, 0, ?)",
            (seen, seen, seen),
        )
        conn.commit()
    store = _store(tmp_path)

    store.touch(_who("proton"))

    with closing(_db(store)) as conn:
        assert conn.execute("pragma user_version").fetchone()[0] == 3
        row = conn.execute(
            "select address, left_at, replaced_by from sessions where key = 'k'"
        ).fetchone()
    assert row == ("claude-x.episteme.abcd", seen, None)
