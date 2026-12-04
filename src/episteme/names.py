"""File names that Windows refuses or changes, checked on every platform."""

from __future__ import annotations

import re

# Device names Windows reserves in every folder, in any case, with or without an extension
# (spaces before the extension do not help: "CON .md" is still CON).
_DEVICE = r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]) *(?:\.|$)"
# Prefix for a name pattern used with ``fullmatch``: refuses a reserved device name.
NOT_RESERVED = rf"(?!{_DEVICE})"
_RESERVED = re.compile(_DEVICE)
WINDOWS_NAMES_HINT = (
    "Drop the device name (CON, PRN, AUX, NUL, COM1-9, LPT1-9), any \":\" "
    "and any final dot or space."
)


def is_reserved_windows_name(part: str) -> bool:
    """True if Windows refuses or changes ``part`` as a file or folder name.

    That is a reserved device name (``CON``, ``PRN``, ``AUX``, ``NUL``, ``COM1``-``COM9``,
    ``LPT1``-``LPT9``) in any case, with or without an extension; a ``:`` anywhere (a drive
    or an alternate data stream); or a final dot or space, which Windows drops.
    """
    if ":" in part or part.endswith((".", " ")):
        return True
    return _RESERVED.match(part) is not None
