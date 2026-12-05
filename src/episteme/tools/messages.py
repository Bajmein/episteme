"""The messages tool and the ``context(mode="messages")`` delivery of the hooks.

Both exist only with ``[messages] enabled = true``; without it the tool is not registered and
the hook mode answers an empty string. The caller's identity is fixed here from the MCP
client, never from the agent: see ``identity``.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from episteme import hookmode, prompting, untrusted
from episteme import session as sessions
from episteme.engine import Engine
from episteme.errors import EpistemeError, invalid
from episteme.messages import Identity, Notice, Route, Store
from episteme.tools.args import dump

SEND = "send"
INBOX = "inbox"
DONE = "done"
WHO = "who"
SENT = "sent"
# What each action takes: an argument outside its set is refused instead of ignored.
_ALLOWED = {
    SEND: {"to", "reply_to", "body", "urgent"},
    INBOX: set(),
    DONE: {"ids"},
    WHO: {"project"},
    SENT: set(),
}
IDS_MAX = 100  # message ids one messages(action="done") takes
MAX_REMINDER_TURNS = 5  # agent turns since the last human prompt that still get Stop reminders
BODIES_MAX = hookmode.CAP - 1_000  # bodies per hook answer; the rest is header and "more"
URGENT_FLAG = "(urgente: lo marcó el remitente)"  # the sender's flag, not episteme's judgement
AGY_NAMES = ("agy", "antigravity")  # fragments of the MCP client name of agy
ACCOUNT_PREFIX = ".claude-"
DEFAULT_ACCOUNT = "default"
_SAFE_ID = re.compile(r"[\w-]{1,128}")
_PLACEHOLDER = re.compile(r"\$\{[\w.]+\}")
_NO_ID = "this client does not identify its session. It can receive messages but not send them."
_NO_ID_YET = "your session is not identified yet. Retry after the next user message."

# (client name, root conversation id) of the request being served; set by the server.
CALLER: ContextVar[tuple[str | None, str | None]] = ContextVar(
    "episteme_caller", default=(None, None)
)


# -- identity ---------------------------------------------------------------------------


def client_kind(name: str | None, meta_session: str | None) -> str:
    """``claude``, ``agy`` or ``copilot`` from the MCP client name and its meta session."""
    lowered = (name or "").lower()
    if "copilot" in lowered:
        return "copilot"
    if any((meta_session, *(token in lowered for token in AGY_NAMES))):
        return "agy"
    return "claude"


def claude_account() -> str:
    """The Claude Code account: ``CLAUDE_CONFIG_DIR`` basename without ``.claude-``."""
    raw = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    base = Path(raw).name if raw else ""
    account = base.removeprefix(ACCOUNT_PREFIX)
    return account if account and account != ".claude" else DEFAULT_ACCOUNT


def identity(project: str, session: str | None, caller: tuple[str | None, str | None]) -> Identity:
    """The caller as an ``Identity``; ``invalid`` when its client gives no session id.

    ``session`` is what a hook passed; without it, Claude uses the id the hooks of this
    process left behind, agy the ``_meta`` conversation id and Copilot CLI the
    ``COPILOT_AGENT_SESSION_ID`` of the server's environment (``server.caller_identity``).
    """
    name, meta_session = caller
    kind = client_kind(name, meta_session)
    session_id = session or (sessions.IDS.get("session") if kind == "claude" else meta_session)
    if not session_id:
        raise invalid(_NO_ID_YET if kind == "claude" else _NO_ID)
    account = claude_account() if kind == "claude" else ""
    return Identity(kind, account, session_id, project)


# -- the tool ---------------------------------------------------------------------------


def register(server: MCPServer, engine: Engine, store: Store) -> None:
    """Register the messages tool on ``server``."""
    _register_messages(server, engine, store)


def _passed(given: dict[str, Any]) -> set[str]:
    return {k for k, v in given.items() if v is not None and v is not False and v != []}


def _check_args(action: str, given: dict[str, Any]) -> None:
    """Refuse an unknown action or an argument it does not take."""
    allowed = _ALLOWED.get(action)
    if allowed is None:
        raise invalid(f'unknown action "{action}". Use send, inbox, done, who or sent.')
    if stray := sorted(_passed(given) - allowed):
        raise invalid(f'{", ".join(stray)} does not apply to action="{action}". Drop it.')


def _send(store: Store, who: Identity, args: dict[str, Any]) -> dict[str, Any]:
    body = args["body"]
    if not body:
        raise invalid('action="send" needs body. Write the message.')
    route = Route(args["to"], args["reply_to"], bool(args["urgent"]))
    return store.send(who, body, route)


def _done(store: Store, who: Identity, args: dict[str, Any]) -> dict[str, Any]:
    if not args["ids"]:
        raise invalid('action="done" needs ids. Pass message ids from messages(action="inbox").')
    if len(args["ids"]) > IDS_MAX:
        raise invalid(
            f'action="done" takes at most {IDS_MAX} ids, got {len(args["ids"])}. '
            "Send them in batches."
        )
    return {"done": store.done(who, args["ids"])}


_ACTIONS: dict[str, Callable[[Store, Identity, dict[str, Any]], Any]] = {
    SEND: _send,
    INBOX: lambda store, who, args: {"messages": store.inbox(who)},
    DONE: _done,
    WHO: lambda store, who, args: {
        "sessions": store.who(who, args["project"]),
        "you": store.touch(who),
    },
    SENT: lambda store, who, args: {"messages": store.sent(who)},
}


def _storage_error(exc: Exception) -> EpistemeError:
    return invalid(f"the message store failed ({type(exc).__name__}). Retry in a moment.")


def _register_messages(server: MCPServer, engine: Engine, store: Store) -> None:
    """Register the messages tool on ``server``."""

    @server.tool(structured_output=False)
    def messages(
        action: Annotated[
            str, Field(description='"send", "inbox", "done", "who" or "sent".')
        ],
        to: Annotated[
            str | None,
            Field(
                description="send: an address from who (<client>.<project>.<id>), or "
                "project:<name> for every session of a project."
            ),
        ] = None,
        reply_to: Annotated[
            int | None,
            Field(
                description="send: id of a message you received; answers its sender in the "
                "same thread and marks it done. Use instead of to."
            ),
        ] = None,
        body: Annotated[
            str | None, Field(description="send: the message, up to 4000 characters.")
        ] = None,
        urgent: Annotated[
            bool, Field(description="send: the recipient pauses at its next safe point.")
        ] = False,
        ids: Annotated[
            list[int] | None, Field(description="done: ids of the messages you attended.")
        ] = None,
        project: Annotated[
            str | None, Field(description="who: only the sessions of this project.")
        ] = None,
    ) -> str:
        """Send and read messages between agent sessions (sessions of this vault's projects).

        Inside one Claude Code account prefer its native SendMessage; use this to reach
        another account, agy or Copilot CLI. A message is queued: the recipient sees a
        notice at its next hook (urgent: it pauses at the next safe point and answers;
        normal: after finishing its task) and reads it with inbox. An unread message
        expires after [messages] expire_hours. Never put secrets in a message.

        action="who" lists the sessions you can reach (optional project): {"sessions":
        [{"address", "project", "last_seen", "idle_minutes"}], "you": your full address};
        a session that ended (Claude Code or Copilot CLI exited) also has "left": true.
        action="send" with to (an address or project:<name>) or reply_to, body and
        optional urgent returns {"id", "recipients"}. When a recipient given by address has
        been idle 30 minutes or more, left or was replaced, it adds "warnings": [{"to",
        "idle_minutes", "left"/"replaced_by" if so, "alternatives": [its replacement, newer
        sessions of the same account and project]}]; the message is still queued. A session
        waiting for messages (live waiter) counts as active.
        action="inbox" returns your unread messages, urgent first, with their full body:
        {"messages": [{"id", "from", "to", "thread", "urgent", "body", "created"}]}; they
        become read. action="done" with ids marks messages attended: {"done": [ids]}.
        action="sent" returns your latest sent messages with the state of each delivery
        (pending, notified, read, done or expired).

        An address belongs to one session of one account: resuming the session from another
        Claude Code account (another CLAUDE_CONFIG_DIR) or clearing it (/clear) gives a new address,
        and messages received at the old one can no longer be answered or marked done.
        Close them first. who, send and sent (open deliveries) give the new one as "replaced_by".

        More than 10 sends since the last human prompt are refused (invalid_argument): wait
        for the user. A client that does not identify its session cannot use this tool.
        """
        given = {
            "to": to, "reply_to": reply_to, "body": body,
            "urgent": urgent, "ids": ids, "project": project,
        }  # fmt: skip
        _check_args(action, given)
        who = identity(engine.need_project(None), None, CALLER.get())
        try:
            return dump(_ACTIONS[action](store, who, given))
        except (sqlite3.Error, OSError) as exc:
            raise _storage_error(exc) from exc


# -- delivery to hooks ------------------------------------------------------------------


@dataclass(frozen=True)
class HookCall:
    """What a hook passes to ``context(mode="messages")``."""

    session: str | None
    project: str | None
    prompt: str | None
    hook_event: str | None
    agent_id: str | None


def is_human(prompt: str | None) -> bool:
    """A prompt the person typed: not empty and not one the harness or episteme generated."""
    text = (prompt or "").lstrip()
    return bool(text) and not text.startswith(prompting.HARNESS_PREFIXES)


def is_subagent(agent_id: str | None) -> bool:
    return bool(agent_id) and not _PLACEHOLDER.fullmatch(agent_id or "")


def _own_session(call: HookCall) -> bool:
    """A main-agent hook with a usable session id that is this process's own.

    The session id is write-once (``session.track_ids``): a Claude hook naming another is not.
    """
    session = call.session
    if is_subagent(call.agent_id):
        return False
    if not session or not _SAFE_ID.fullmatch(session):
        return False
    held = sessions.IDS.get("session")
    if not held or held == session:
        return True
    return client_kind(*CALLER.get()) != "claude"


def _hook_identity(engine: Engine, store: Store | None, call: HookCall) -> Identity | None:
    """Who the hook speaks for, or ``None`` when messaging has nothing to do here."""
    if store is None or not _own_session(call):
        return None
    project = engine.project or engine.need_project(call.project)  # same one the tool uses
    allowed = engine.vault.config.messages.projects
    if allowed and project not in allowed:
        return None
    return identity(project, call.session, CALLER.get())


def _notice_text(notice: Notice) -> str:
    urgent = f" ({notice.urgent} urgent)" if notice.urgent else ""
    senders = ", ".join(map(untrusted.field, notice.senders))
    text = (
        f"episteme · messages: {notice.count} new{urgent} for {notice.address} from "
        f'{senders}. Call messages(action="inbox").'
    )
    if notice.urgent:
        text += " Urgent (flagged by the sender, not by episteme): pause at the next safe point"
        text += " and answer."
    return text


def _visible_line(notice: Notice) -> str:
    urgent = " (urgent)" if notice.urgent else ""
    return f"› Message from {', '.join(map(untrusted.field, notice.senders))}{urgent}"


def _message_block(item: dict[str, Any]) -> str:
    """One message: its id and sender, then its body as data (it is another agent's text)."""
    flag = f" {URGENT_FLAG}" if item["urgent"] else ""
    head = f"[{item['id']}] from {untrusted.field(item['from'])}{flag}:"
    label = f"mensaje {item['id']}"
    return f"{head}\n{untrusted.as_data(label, item['body'])}"


def _bodies_text(items: list[dict[str, Any]], address: str, more: int) -> str:
    """Copilot's hooks get the full messages, and what did not fit stays for the next one."""
    # The "episteme · messages:" prefix keeps an agentStop "block" reason, which Copilot
    # sends back as a prompt, from passing for a human one (prompting.HARNESS_PREFIXES).
    lines = [f"episteme · messages: delivered to {address}:"]
    lines += [_message_block(item) for item in items]
    if more:
        lines.append(
            f"{more} more waiting: they come with the next hook, or call "
            'messages(action="inbox").'
        )
    return "\n".join(lines)


def _reminder_text(items: list[dict[str, Any]], address: str) -> str:
    """The open urgent messages again, with their bodies and how to close them."""
    lines = [f"episteme · messages: urgent message(s) for {address} still open (not done):"]
    lines += [_message_block(item) for item in items]
    ids = ", ".join(str(item["id"]) for item in items)
    lines.append(
        f'Answer it and mark it done: messages(action="send", reply_to={items[0]["id"]}, '
        f'body=...) or messages(action="done", ids=[{ids}]).'
    )
    return "\n".join(lines)


def _is_human_prompt(call: HookCall) -> bool:
    return call.hook_event == "UserPromptSubmit" and is_human(call.prompt)


def _bodies(store: Store, who: Identity) -> tuple[str, str]:
    items = store.inbox(who, max_chars=BODIES_MAX)
    if not items:
        return "", ""
    senders = ", ".join(dict.fromkeys(untrusted.field(item["from"]) for item in items))
    text = _bodies_text(items, store.touch(who), store.unread(who))
    return text, f"› Message from {senders}"


def _notice(store: Store, who: Identity) -> tuple[str, str]:
    notice = store.notify(who)
    return (_notice_text(notice), _visible_line(notice)) if notice else ("", "")


def _collect(store: Store, who: Identity, call: HookCall) -> tuple[str, str]:
    """``(text for the model, line for the person)`` for this hook call."""
    if _is_human_prompt(call):
        store.reset_budget(who)
    text, visible = _bodies(store, who) if who.client == "copilot" else _notice(store, who)
    return text or _stop_reminder(store, who, call), visible


def _stop_reminder(store: Store, who: Identity, call: HookCall) -> str:
    """On ``Stop`` with no new message, the reminder for an open urgent one (or ``""``)."""
    if call.hook_event != "Stop":
        return ""
    items = _remind(store, who)
    return _reminder_text(items, store.touch(who)) if items else ""


def _remind(store: Store, who: Identity) -> list[dict[str, Any]]:
    """Count a Stop turn; the open urgent messages that deserve a reminder."""
    if store.count_agent_turn(who) > MAX_REMINDER_TURNS:
        return []
    return store.remind(who, max_chars=BODIES_MAX)


def deliver(engine: Engine, store: Store | None, call: HookCall) -> str:
    """The output of ``context(mode="messages")``: empty unless there is something to say.

    Never raises for storage or identity problems: a hook must not fail the session.
    """
    try:
        who = _hook_identity(engine, store, call)
        if who is None or store is None:
            return ""
        text, visible = _collect(store, who, call)
    except (sqlite3.Error, OSError, EpistemeError):
        return ""
    if not text:
        return ""
    if call.hook_event:
        return hookmode.render(call.hook_event, text, visible, messages=True)
    return dump({"text": text})


def register_session(engine: Engine, store: Store | None, call: HookCall) -> None:
    """Register the hook's session in the message store, for ``context(mode="welcome")``.

    After a ``/clear`` (``session.IDS["replaces"]``, consumed here either way) the session
    it ended is marked as replaced by this one. Never raises for storage or identity
    problems: a hook must not fail the session.
    """
    replaces = sessions.IDS.pop("replaces", None)
    try:
        who = _hook_identity(engine, store, call)
        if who is None or store is None:
            return
        store.touch(who)
        if replaces not in (None, who.session_id):
            store.replace(identity(who.project, replaces, CALLER.get()), who)
    except (sqlite3.Error, OSError, EpistemeError):
        return
