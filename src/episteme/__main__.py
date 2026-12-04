"""Entry point: parse --vault and --project, validate and start the stdio server."""

from __future__ import annotations

import argparse
import contextlib
import os
import sqlite3
import sys
from pathlib import Path

from episteme.errors import StartupError
from episteme.perms import FILE_MODE, make_private_dir
from episteme.vault import CONFIG_FILE

DEFAULT_TOML = """\
# Vault global de episteme, creado al arrancar sin --vault ni EPISTEME_VAULT.
# Una ruta que no está en ninguna zona es de solo lectura.

[zones."memory"]
mode = "memory"

# Estado de la sesión: solo lo escribe el tool session (se añade aunque no se declare).
[zones."sesiones"]
mode = "session"

# Estado de la sesión (descomenta para cambiar).
# [session]
# extract = true                # orden de extracción tras /clear, compact sin gate y al retomar
# compact_state = true          # el resumen de compactación escribe el estado de la sesión
# archive_days = 7              # días sin guardar antes de archivar el estado (entero >= 1)
# nudge_every = 0               # mensajes sin guardar antes del aviso (entero >= 0; 0 lo apaga)

# Mantención al abrir la primera sesión del periodo (descomenta para cambiar).
# [maintenance]
# every_days = 1           # periodo en días (entero >= 1)
# notify = true            # avisa de pendientes de review (solo lectura)
# archive_expired = false  # archiva las memorias vencidas

# Respaldo .tar.gz del vault; sin esta tabla no hay respaldo (dir es obligatorio).
# [backup]
# dir = "~/backups/episteme"   # ruta absoluta, fuera del vault
# keep = 14                    # respaldos que se conservan (entero >= 1)
"""


def _check_fts5() -> None:
    try:
        with contextlib.closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("create virtual table t using fts5(x)")
    except sqlite3.OperationalError as exc:
        raise StartupError(
            "this Python's SQLite has no FTS5 support. Use a Python build with FTS5."
        ) from exc


def default_vault() -> Path:
    return Path.home() / ".episteme"


def resolve_vault(arg: str | None) -> Path:
    """Return the vault from ``--vault``, ``EPISTEME_VAULT`` or ``~/.episteme``.

    An explicit path must already be a vault; only the default one is created when missing.
    """
    raw = arg or os.environ.get("EPISTEME_VAULT") or _default_vault_raw()
    return _check_vault_path(raw)


def _default_vault_raw() -> str:
    """The default vault path as a string, creating it (owner-only) when missing."""
    path = default_vault()
    if not path.exists():
        make_private_dir(path)
        fd = os.open(path / CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(DEFAULT_TOML)
    return str(path)


def _check_vault_path(raw: str) -> Path:
    """The vault at ``raw`` once it is absolute, an existing directory and has the config."""
    path = Path(raw)
    if not path.is_absolute():
        raise StartupError(f'vault path "{raw}" is not absolute. Pass an absolute path.')
    if not path.is_dir():
        raise StartupError(f'vault path "{raw}" does not exist or is not a directory.')
    if not (path / CONFIG_FILE).is_file():
        raise StartupError(
            f'"{raw}" has no {CONFIG_FILE}. '
            "Create it at the vault root to mark the folder as a vault."
        )
    return path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="episteme", description="MCP server for an episteme Markdown vault."
    )
    parser.add_argument(
        "--vault", help="absolute path of the vault (or EPISTEME_VAULT; default ~/.episteme)"
    )
    parser.add_argument("--project", help="default project for memory tools, e.g. fabrik")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        vault = resolve_vault(args.vault)
        _check_fts5()
        from episteme.server import build_server

        server = build_server(vault, args.project)
    except StartupError as exc:
        print(f"episteme: {exc}", file=sys.stderr)
        sys.exit(2)
    server.run("stdio")


if __name__ == "__main__":
    main()
