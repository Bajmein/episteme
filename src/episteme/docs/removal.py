"""``docs(action="remove")``: move a whole suite to the trash and drop its zone."""

from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from episteme.docs.inbox import inbox_dir
from episteme.docs.status import find_zone, manifest_path, suite_notes
from episteme.errors import invalid
from episteme.perms import make_private_dir
from episteme.vault import INDEX_DIR, Vault, Zone, today

if TYPE_CHECKING:
    from episteme.engine import Engine

TRASH_DIR = f"{INDEX_DIR}/trash"


def _trash_target(vault: Vault, zone: Zone) -> Path:
    """``.index/trash/<zone with - for />-<date>``, with ``-2``, ``-3``… if it is taken."""
    name = f"{zone.path.replace('/', '-')}-{today().isoformat()}"
    target = vault.root / TRASH_DIR / name
    n = 2
    while os.path.lexists(target):
        target = vault.root / TRASH_DIR / f"{name}-{n}"
        n += 1
    return target


def _check_removable(vault: Vault, zone: Zone) -> None:
    """Refuse a suite that is, or sits under, a symlink, or holds another zone.

    Moving it would take what the link points to, or that other zone, with it.
    """
    if _through_symlink(vault, zone.path):
        raise invalid(f"{zone.path} is a symlink or sits under one. Remove the link by hand.")
    vault.resolve(zone.path)
    inner = [z.path for z in vault.config.zones if z.path.startswith(zone.path + "/")]
    if inner:
        raise invalid(
            f"{zone.path} holds the zone {', '.join(inner)}. "
            "Move or remove that zone by hand first."
        )


def _through_symlink(vault: Vault, rel: str) -> bool:
    """True if ``rel`` or any folder above it inside the vault is a symlink."""
    parts = PurePosixPath(rel).parts
    return any(os.path.islink(vault.root.joinpath(*parts[:n])) for n in range(1, len(parts) + 1))


def _move(source: Path, target: Path) -> bool:
    """Move the suite folder to ``target``; False if there is no folder to move."""
    if not source.is_dir():
        return False
    make_private_dir(target.parent)
    os.replace(source, target)
    return True


def docs_remove(engine: Engine, suite: str) -> dict[str, Any]:
    """Move suite ``suite`` to ``.index/trash/``, drop its zone, inbox and notes.

    Order: the folder goes to the trash, then the zone leaves episteme.toml (if that write
    fails the folder is moved back), then the inbox is deleted and the index refreshed. A
    failure before the zone write changes nothing; after it, only the inbox can be left behind.
    The inbox (downloaded bodies) is the one thing deleted rather than moved.
    """
    vault = engine.vault
    zone = find_zone(vault, suite)
    _check_removable(vault, zone)
    notes = [p for p in suite_notes(engine, zone) if p != manifest_path(zone)]
    source = vault.root / zone.path
    with vault.write_lock():
        text = vault.zone_removed_text(zone.path)
        target = _trash_target(vault, zone)
        moved = _move(source, target)
        try:
            vault.write_zones(text)
        except BaseException:
            if moved:
                os.replace(target, source)
            raise
    shutil.rmtree(inbox_dir(vault, zone), ignore_errors=True)  # the suite is gone either way
    engine.index.refresh()
    return {
        "suite": zone.path,
        "removed": True,
        "trash": target.relative_to(vault.root).as_posix() if moved else None,
        "notes": len(notes),
    }
