"""One positive and one negative per credential pattern of ``find_secrets``.

The examples are built from pieces so that no full token sits in the source, where a
secret scanner would flag it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import mcp_client

from episteme.memory import REDACTED, find_secrets, redact_secrets

A20 = "aB3dE5fG7hJ9kL1mN3pQ"
HEX32 = "0123456789abcdef" * 2
B64 = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo"

POSITIVES = [
    ("Slack app token", "xa" + "pp-1-A0B1C2D3E4-1234567890-" + HEX32),
    ("Slack webhook", "https://hooks.slack" + ".com/services/T0ABC1234/B0DEF5678/" + A20 + "xyz"),
    ("Google OAuth token", "ya" + "29." + A20 + A20),
    ("GitLab token", "gl" + "pat-" + A20),
    ("PyPI token", "py" + "pi-AgE" + "IcHlwaS5vcmc" + A20 + A20 + A20),
    ("SendGrid API key", "S" + "G." + A20 + "xy" + "." + A20 + A20 + "xyz"),
    ("DigitalOcean token", "dop" + "_v1_" + HEX32 + HEX32),
    ("Stripe key", "rk" + "_live_" + A20),
    ("Stripe key", "sk" + "_test_" + A20),
    ("Azure storage key", "DefaultEndpointsProtocol=https;Account" + "Key=" + B64 + B64 + "=="),
    ("Basic auth header", "Authorization: " + "Basic " + B64),
    ("Twilio API key", "S" + "K" + HEX32),
    ("Discord bot token", "M" + "TA" + A20 + "xyz" + ".Gh1jKl." + A20 + "abcdefghij"),
    ("xAI API key", "x" + "ai-" + A20),
    ("Linear API key", "lin" + "_api_" + A20),
    ("private key", "-----BEGIN PGP PRIVATE KEY " + "BLOCK-----"),
    ("credential assignment", "pwd=" + "s3cretValue!"),
    ("credential assignment", "contraseña: " + "Hunter2Hunter2"),
    ("credential assignment", "clave = " + "Zq8rT7yU6"),
    ("credential assignment", "credentials: " + "aZq8rT7yU6"),
    ("credential assignment", "api_key=" + "QwErTyUiOpAsDfGhJkLz"),
]

NEGATIVES = [
    "the xapp- prefix names Slack app tokens",
    "ya29 is the prefix of a Google OAuth token",
    "glpat-short",
    "pypi-release notes",
    "SG.small.thing",
    "dop_v1_abc",
    "rk_live_ and sk_test_ are Stripe prefixes",
    "hooks.slack.com/services is the webhook host",
    "AccountKey=<your key>",
    "Authorization: Basic <base64>",
    "SKU" + "0123456789abcdef",
    "Mr. Smith wrote a long sentence. Then another one.",
    "xai-grok",
    "lin_api_ is the Linear prefix",
    "-----BEGIN PGP PUBLIC KEY " + "BLOCK-----",
    "pwd: /home/user",
    "contraseña: la de siempre",
    "clave: ConfiguraciónGeneral",
    "token: identificadorlargo",
    "token: GetTokenFromEnv(x)",
    "secret=ShortMixed",
    "token: MyTokenProviderClass",
    "api_key=settings.API_KEY_VALUE",
]


@pytest.mark.parametrize(("kind", "text"), POSITIVES)
def test_find_secrets_names_the_credential_when_the_pattern_matches(kind: str, text: str) -> None:
    assert find_secrets(f"see {text} here") == kind


@pytest.mark.parametrize("text", NEGATIVES)
def test_find_secrets_ignores_text_when_it_only_looks_like_a_prefix(text: str) -> None:
    assert find_secrets(text) is None


@pytest.mark.parametrize(("kind", "text"), POSITIVES)
def test_redact_secrets_removes_the_credential_when_the_pattern_matches(
    kind: str, text: str
) -> None:
    redacted = redact_secrets(f"see {text} here")

    assert REDACTED in redacted
    assert find_secrets(redacted) is None


def test_redact_secrets_drops_a_whole_pgp_block_when_it_has_an_end_line() -> None:
    begin, end = "-----BEGIN PGP PRIVATE KEY BLOCK-----", "-----END PGP PRIVATE KEY BLOCK-----"
    text = f"before\n{begin}\nVersion: GnuPG v2\n\n{B64}\n{B64}\n=AbCd\n{end}\nafter"

    redacted = redact_secrets(text)

    assert redacted == f"before\n{REDACTED}\nafter"


@pytest.mark.anyio
async def test_read_and_search_warn_without_redacting_when_a_note_holds_a_key(
    vault: Path,
) -> None:
    token = "gl" + "pat-" + A20
    note = vault / "docs" / "zorbclave.md"
    note.write_text(f"# Zorbclave\n\nDeploy con {token} aquí.\n", encoding="utf-8", newline="")
    async with mcp_client(vault) as c:
        read = await c.ok("read", note="docs/zorbclave.md")
        many = await c.ok("read", notes=["docs/zorbclave.md"])
        found = await c.ok("search", query="zorbclave")

    assert read["warnings"] == ["GitLab token in docs/zorbclave.md"]
    assert token in read["content"]
    assert many["notes"][0]["warnings"] == read["warnings"]
    assert found["warnings"] == read["warnings"]


@pytest.mark.anyio
async def test_read_and_search_have_no_warnings_when_notes_are_clean(vault: Path) -> None:
    async with mcp_client(vault) as c:
        found = await c.ok("search", query="watchdog")
        read = await c.ok("read", note=found["results"][0]["path"])

    assert "warnings" not in found
    assert "warnings" not in read


@pytest.mark.parametrize(
    "url", ["redis://:" + "s3cr3tpw" + "@host:6379", "postgres://:" + "pw1234xyz" + "@h/db"]
)
def test_password_in_a_url_without_user_is_found_and_redacted(url: str) -> None:
    assert find_secrets(f"url {url}") == "password in URL"
    assert find_secrets(redact_secrets(f"url {url}")) is None


@pytest.mark.parametrize("text", ["http://host:8080/", "mail user@host.com", "http://host:8080/a@b"])
def test_plain_urls_and_addresses_are_not_credentials(text: str) -> None:
    assert find_secrets(text) is None


def test_pgp_block_with_comment_and_hash_headers_is_found() -> None:
    begin = "-----BEGIN PGP PRIVATE KEY " + "BLOCK-----"
    text = f"{begin}\nComment: x y\nHash: SHA256\nVersion: 1\n\n{B64}\n{B64}\n=AbCd\n"
    assert find_secrets(text) == "private key"


@pytest.mark.parametrize(
    "text",
    [
        "PWD=/home/someone/projects/agentic",
        "token: SomeLongName-With-Dashes",
        "password: see-the-Vault-entry-name",
    ],
)
def test_paths_and_word_runs_are_not_assigned_secrets(text: str) -> None:
    assert find_secrets(text) is None


def test_pascal_case_prose_with_short_words_is_not_an_assigned_secret() -> None:
    assert find_secrets("secret: HelloWorldThisIsAProse") is None
    assert find_secrets("token=getUserNameFromTheCache") is None
