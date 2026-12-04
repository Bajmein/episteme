"""The recall tool: list and change ``[recall] groups`` of episteme.toml."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from episteme.engine import Engine
from episteme.errors import invalid
from episteme.memory.schema import _PROJECT_NAME
from episteme.tools.args import dump
from episteme.vault import Recall

LIST = "list"
ADD = "add"
REMOVE = "remove"
MIN_GROUP = 2  # the parser refuses a group with fewer projects
# What each action takes: an argument outside its set is refused instead of ignored.
_ALLOWED = {
    LIST: set(),
    ADD: {"projects", "group"},
    REMOVE: {"projects", "group"},
}
# What each action needs at least one of.
_NEEDS = {LIST: set(), ADD: {"projects"}, REMOVE: {"projects", "group"}}
NOTE = "Other open sessions see this from their next session."


def register(server: MCPServer, engine: Engine) -> None:
    """Register the recall tool on ``server``."""
    _register_recall(server, engine)


def _passed(given: dict[str, Any]) -> set[str]:
    """The arguments given a value (not None, not an empty list)."""
    return {k for k, v in given.items() if v not in (None, [])}


def _check_needs(action: str, passed: set[str]) -> None:
    needs = _NEEDS[action]
    if needs and not needs & passed:
        raise invalid(
            f'action="{action}" needs {" or ".join(sorted(needs))}. Call list to see the groups.'
        )


def _check_args(action: str, given: dict[str, Any]) -> None:
    """Refuse an unknown action, an argument it does not take, or a call with nothing to do."""
    allowed = _ALLOWED.get(action)
    if allowed is None:
        raise invalid(f'unknown action "{action}". Use "list", "add" or "remove".')
    passed = _passed(given)
    if stray := sorted(passed - allowed):
        raise invalid(f'{", ".join(stray)} does not apply to action="{action}". Drop it.')
    _check_needs(action, passed)


def _check_shape(name: str) -> None:
    """Refuse an empty name or one the memories' ``project`` could not hold."""
    if not name:
        raise invalid("a project name is empty. Pass non-empty project names.")
    if not _PROJECT_NAME.fullmatch(name):
        raise invalid(
            f'"{name}" is not a project name. Use letters, digits, ".", "-" and "_" '
            "(up to 64), as in the memories' project."
        )


def _check_name(name: str, recall: Recall) -> None:
    """Refuse an empty name, one that is not a project name, ``_shared`` and a private project."""
    _check_shape(name)
    if name == "_shared":
        raise invalid('"_shared" is always included. Drop it from projects.')
    if name in recall.private:
        raise invalid(
            f'"{name}" is private in episteme.toml; only the person can change that list. '
            "Leave it out of the group."
        )


def _projects(projects: list[str], recall: Recall) -> list[str]:
    """``projects`` without repeats, each one checked with ``_check_name``."""
    names = list(dict.fromkeys(projects))
    for name in names:
        _check_name(name, recall)
    return names


def _check_group(group: int, groups: list[list[str]]) -> None:
    if not 0 <= group < len(groups):
        raise invalid(f"group {group} does not exist. Call recall(action=\"list\") for indexes.")


def _add(groups: list[list[str]], names: list[str], group: int | None) -> list[list[str]]:
    if group is None:
        if len(names) < MIN_GROUP:
            raise invalid(f"a new group needs at least {MIN_GROUP} projects. Pass more projects.")
        return [*groups, names]
    _check_group(group, groups)
    merged = list(dict.fromkeys([*groups[group], *names]))
    return [merged if i == group else g for i, g in enumerate(groups)]


def _remove(
    groups: list[list[str]], names: list[str] | None, group: int | None
) -> list[list[str]]:
    if group is not None:
        _check_group(group, groups)
    kept: list[list[str]] = []
    for i, members in enumerate(groups):
        left = members
        if group is None or i == group:
            left = [] if names is None else [p for p in members if p not in names]
        if len(left) >= MIN_GROUP:
            kept.append(left)
    return kept


def _view(recall: Recall) -> dict[str, Any]:
    return {"groups": [list(g) for g in recall.groups], "private": sorted(recall.private)}


def _change(engine: Engine, action: str, projects: list[str] | None, group: int | None) -> str:
    def change(recall: Recall) -> list[list[str]]:
        """The new groups from those in episteme.toml now (run under the vault's write lock)."""
        groups = [list(g) for g in recall.groups]
        if action == ADD:
            return _add(groups, _projects(projects or [], recall), group)
        return _remove(groups, projects, group)

    return dump({**_view(engine.vault.update_recall_groups(change)), "note": NOTE})


def _register_recall(server: MCPServer, engine: Engine) -> None:
    """Register the recall tool on ``server``."""

    @server.tool(structured_output=False)
    def recall(
        action: Annotated[
            str,
            Field(description='"list" shows the groups; "add" and "remove" change them.'),
        ],
        projects: Annotated[
            list[str] | None,
            Field(
                description="add: projects for a new group (2 or more), or to add to group. "
                "remove: projects to take out of group, or out of every group."
            ),
        ] = None,
        group: Annotated[
            int | None,
            Field(description="0-based index of a group, as list returns them."),
        ] = None,
    ) -> str:
        """List or change the project groups of the per-message recall ([recall] groups).

        The per-message recall also searches the other projects of the current project's
        groups (sibling memories show " · <project>"). The groups live in episteme.toml;
        this tool writes only [recall] groups and keeps the rest of the file as it is.

        action="list" returns JSON {"groups": [[...]], "private": [...]}.
        action="add" without group creates a group with projects (2 or more); with group,
        adds projects to that group. action="remove" with group and no projects deletes the
        group; with group and projects takes them out of it; with projects and no group takes
        them out of every group. A group left with fewer than 2 projects is deleted.
        add and remove return the same JSON plus "note". Repeated projects are dropped.

        [recall] private lists projects that may never join a group: adding one fails
        (invalid_argument), and only the person changes that list, by hand. "_shared" is
        always searched and never goes in a group. A change applies at once in this
        session; other open sessions see it from their next session.
        """
        _check_args(action, {"projects": projects, "group": group})
        if action == LIST:
            return dump(_view(engine.vault.config.recall))
        return _change(engine, action, projects, group)
