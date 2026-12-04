"""Credential detection for memories."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from episteme.errors import invalid

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")),
    ("AWS access key", re.compile(r"(?<![A-Za-z0-9_-])(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9_-])gh[pousr]_[A-Za-z0-9]{36}")),
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9_-])github_pat_[A-Za-z0-9_]{22,}")),
    ("Anthropic API key", re.compile(r"(?<![A-Za-z0-9_-])sk-ant-[A-Za-z0-9_-]{20,}")),
    ("API key", re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}")),
    (
        "Bearer token",
        re.compile(r"(?<![A-Za-z0-9_-])Bearer\s+[A-Za-z0-9._~+/-]{20,}", re.IGNORECASE),
    ),
    ("Stripe live key", re.compile(r"(?<![A-Za-z0-9_-])sk_live_[A-Za-z0-9]{16,}")),
    ("Stripe key", re.compile(r"(?<![A-Za-z0-9_-])(?:rk_live|sk_test|rk_test)_[A-Za-z0-9]{16,}")),
    ("npm token", re.compile(r"(?<![A-Za-z0-9_-])npm_[A-Za-z0-9]{36}")),
    ("Hugging Face token", re.compile(r"(?<![A-Za-z0-9_-])hf_[A-Za-z0-9]{30,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9_-])xox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Slack app token", re.compile(r"(?<![A-Za-z0-9_-])xapp-[A-Za-z0-9-]{20,}")),
    (
        "Slack webhook",
        re.compile(r"hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{20,}"),
    ),
    ("Google OAuth token", re.compile(r"(?<![A-Za-z0-9_-])ya29\.[A-Za-z0-9_-]{30,}")),
    ("GitLab token", re.compile(r"(?<![A-Za-z0-9_-])glpat-[A-Za-z0-9_-]{20,}")),
    ("PyPI token", re.compile(r"(?<![A-Za-z0-9_-])pypi-AgE[A-Za-z0-9_-]{50,}")),
    ("DigitalOcean token", re.compile(r"(?<![A-Za-z0-9_-])dop_v1_[a-f0-9]{64}")),
    ("Azure storage key", re.compile(r"AccountKey=[A-Za-z0-9+/]{40,}={0,2}")),
    (
        "Basic auth header",
        re.compile(r"Authorization:\s*Basic\s+[A-Za-z0-9+/]{16,}={0,2}", re.IGNORECASE),
    ),
    # From AgentShield v1.6.0, src/rules/secrets.ts (affaan-m/agentshield, MIT license).
    ("SendGrid API key", re.compile(r"(?<![A-Za-z0-9_-])SG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}")),
    ("Twilio API key", re.compile(r"(?<![A-Za-z0-9_-])SK[a-f0-9]{32}\b")),
    (
        "Discord bot token",
        re.compile(r"(?<![A-Za-z0-9_.-])[MN][A-Za-z0-9]{23,}\.[\w-]{6}\.[\w-]{27,}"),
    ),
    ("xAI API key", re.compile(r"(?<![A-Za-z0-9_-])xai-[A-Za-z0-9_-]{20,}")),
    ("Linear API key", re.compile(r"(?<![A-Za-z0-9_-])lin_api_[A-Za-z0-9]{20,}")),
    ("Google API key", re.compile(r"(?<![A-Za-z0-9_-])AIza[A-Za-z0-9_-]{35}")),
    (
        "JWT",
        re.compile(
            r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{7,}\.eyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{10,}"
        ),
    ),
)
_URL_CREDENTIALS = re.compile(r"://[^\s/:@]*:([^\s/@]{6,})@")
# The key may be quoted (JSON) and end in ``key``/``access_key`` (``AWS_SECRET_ACCESS_KEY``);
# ``password_hash`` and the like do not match. The value must still pass _looks_like_value.
_ASSIGNED_SECRET = re.compile(
    r"(?:password|passwd|pwd|contraseña|clave|credentials?|secret|token|api[_-]?key)(?:[_-]?(?:access[_-]?)?key)?[\"'`]?"
    r"\s*[:=]\s*[\"'`]?([^\s\"'`,;]{8,})(?<![:=])",
    re.IGNORECASE,
)
# A digit-less assigned value counts only from this length, with upper and lower case.
_MIXED_CASE_MIN = 16
_TOKEN_CHARS = re.compile(r"[A-Za-z0-9_+/=-]+")
_IDENTIFIER = re.compile(r"[A-Z]?[a-z]+(?:[A-Z][a-z]*)+")  # camelCase or PascalCase words
_MAX_CAPITAL_SHARE = 3  # a name has at most one capital per this many letters; a random key more
_WORD_RUN = re.compile(r"[A-Za-z]+(?:[-_][A-Za-z]+)+")  # words joined by - or _
_ENV_REFERENCE = re.compile(r"\$(?:[A-Z_][A-Z0-9_]*|\{[A-Z_][A-Z0-9_]*\})")
_PLACEHOLDER_PASSWORDS = {
    "pass",
    "password",
    "passwd",
    "clave",
    "secret",
    "changeme",
    "example",
    "redacted",
    "your_password",
    "your-password",
    "yourpassword",
    "contraseña",
    "tu_clave",
}


def _is_placeholder(password: str) -> bool:
    """True for an example value: ``<x>``, ``$NAME``, ``${NAME}``, ``***``, ``changeme``..."""
    if password[0] == "$":
        return _ENV_REFERENCE.fullmatch(password) is not None
    return (
        password[0] in "<{[%*"
        or set(password) <= {"*", "x", "X", "."}
        or password.lower() in _PLACEHOLDER_PASSWORDS
    )


def _normalize(text: str) -> str:
    """NFKC text without format characters (zero-width and similar), so they cannot hide a key."""
    flat = unicodedata.normalize("NFKC", text)
    return "".join(c for c in flat if unicodedata.category(c) != "Cf")


def _is_code_or_reference(value: str) -> bool:
    """True for a value with brackets, a URL or a path."""
    return bool(set(value) & set("()[]{}<>")) or "://" in value or value[0] in "/~."


def _looks_like_value(value: str) -> bool:
    """True when an assigned value is not code, a reference or a URL (``_URL_CREDENTIALS``
    covers those): no brackets or path, and a digit or a long mixed-case run
    (``_is_mixed_case``)."""
    if _is_code_or_reference(value):
        return False
    return any(c.isdigit() for c in value) or _is_mixed_case(value)


def _is_identifier(value: str) -> bool:
    """True for letters-only camelCase or PascalCase words, even with short ones (``IsA``)."""
    capitals = sum(c.isupper() for c in value)
    return (
        _IDENTIFIER.fullmatch(value) is not None
        and capitals * _MAX_CAPITAL_SHARE <= len(value)
    )


def _is_mixed_case(value: str) -> bool:
    """True for a long token-like run with upper and lower case that is not a camelCase name."""
    return (
        len(value) >= _MIXED_CASE_MIN
        and _TOKEN_CHARS.fullmatch(value) is not None
        and not _is_identifier(value)
        and _WORD_RUN.fullmatch(value) is None
        and any(c.isupper() for c in value)
        and any(c.islower() for c in value)
    )


def _is_real(value: str, strict: bool) -> bool:
    """True for a value that is not a placeholder (and, if ``strict``, looks like a value)."""
    return not _is_placeholder(value) and (_looks_like_value(value) or not strict)


def _real_passwords(pattern: re.Pattern[str], text: str, strict: bool = False) -> list[str]:
    return [v for m in pattern.finditer(text) if _is_real(v := m.group(1), strict)]


def _credential_hits(text: str) -> list[tuple[str, str]]:
    """``(type, matched text)`` for every credential in ``text``, in pattern order."""
    text = _normalize(text)
    hits = [(name, m.group(0)) for name, p in SECRET_PATTERNS for m in p.finditer(text)]
    hits += [("credential assignment", v) for v in _real_passwords(_ASSIGNED_SECRET, text, True)]
    hits += [("password in URL", v) for v in _real_passwords(_URL_CREDENTIALS, text)]
    return hits


def find_secrets(text: str) -> str | None:
    """Name of the first credential type found in ``text`` (never the value), else None.

    Best effort: it covers common formats, not every provider.
    """
    hits = _credential_hits(text)
    return hits[0][0] if hits else None


REDACTED = "[credencial omitida]"
# The whole PEM block, not only the header SECRET_PATTERNS detects: up to its END line across
# base64 tokens and RFC 1421 headers, or, without one, up to the first line that is neither (so
# a truncated key never swallows the text up to the END line of a later key). Tokens may be
# split by newlines, spaces, quote marks ("> ") or an escaped "\n" (a key inside JSON).
_PEM_NL = r"(?:\r?\n|(?:\\r)?\\n)"
# Possessive quantifiers: a header line or a run of separators is taken whole, never split, so a
# long text without an END line cannot make the search backtrack.
_PEM_HEADER = r"(?:Proc-Type|DEK-Info|Comment|Version|Hash):[^\r\n\\]*+"
_PEM_TOKEN = rf"(?:[A-Za-z0-9+/=]++|{_PEM_HEADER})"
_PEM_SEP = r"(?:\s|(?:\\r)?\\n|>)++"
_PEM_LINE = rf"[ \t>]*+(?:[A-Za-z0-9+/=]++|{_PEM_HEADER})[ \t]*+(?=\r?\n|\\|\"|\Z)"
_PEM_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
    rf"(?:(?:{_PEM_SEP}{_PEM_TOKEN})*?{_PEM_SEP}-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
    rf"|[ \t]*(?:{_PEM_NL}{_PEM_LINE})*)"
)


def _redact_values(pattern: re.Pattern[str], text: str, strict: bool) -> str:
    """Replace group 1 of each real (non-placeholder) match, keeping the text around it."""

    def replace(m: re.Match[str]) -> str:
        if not _is_real(m.group(1), strict):
            return m.group(0)
        start, end = m.start(1) - m.start(), m.end(1) - m.start()
        return m.group(0)[:start] + REDACTED + m.group(0)[end:]

    return pattern.sub(replace, text)


def redact_secrets(text: str) -> str:
    """``text`` with every credential ``find_secrets`` sees replaced by ``REDACTED``.

    For generated text that must not be lost (a compaction summary): it never refuses. A
    private key goes whole, up to its END line. The rest of the text is kept as is, unless a
    key is hidden with zero-width or full-width characters: then the result is the NFKC form
    the patterns match on.
    """
    redacted = _redact_all(text)
    if _credential_hits(redacted):
        redacted = _redact_all(_normalize(redacted))
    return redacted


def _redact_all(text: str) -> str:
    text = _PEM_BLOCK.sub(REDACTED, text)
    for _, pattern in SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    text = _redact_values(_ASSIGNED_SECRET, text, strict=True)
    return _redact_values(_URL_CREDENTIALS, text, strict=False)


def has_new_secrets(new: str, old: str) -> bool:
    """True when ``new`` holds a credential that ``old`` does not (a replaced one counts)."""
    added = Counter(v for _, v in _credential_hits(new)) - Counter(
        v for _, v in _credential_hits(old)
    )
    return bool(added)


def _strings_in(value: Any) -> list[str]:
    """Every string in ``value``, going into lists and dicts (keys included)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (*_strings_in(k), *_strings_in(v))]
    if isinstance(value, (list, tuple, set)):
        return [s for item in value for s in _strings_in(item)]
    return []


def _reject_secrets(field: str, value: Any) -> None:
    for item in _strings_in(value):
        found = find_secrets(item)
        if found:
            raise invalid(
                f"{field} looks like a secret ({found}). "
                "Remove it and say where it is stored instead."
            )
