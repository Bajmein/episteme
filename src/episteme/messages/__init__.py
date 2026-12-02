"""Opt-in messaging between agent sessions (``[messages]``): the SQLite store."""

from episteme.messages.store import (
    MAX_BODY,
    MAX_SENDS,
    Address,
    Identity,
    Notice,
    Store,
    parse_address,
)

__all__ = ["MAX_BODY", "MAX_SENDS", "Address", "Identity", "Notice", "Store", "parse_address"]
