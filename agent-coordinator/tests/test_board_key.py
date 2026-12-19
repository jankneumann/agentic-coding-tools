"""Board keys: a person's proof of identity for the message board (D7).

Only SHA-256 digests are configured, in ``COORDINATION_BOARD_KEYS``. The key
itself is never stored, logged or returned.
"""

from __future__ import annotations

import json
import logging

import pytest

from src.agents_config import (
    BOARD_KEYS_ENV,
    hash_board_key,
    parse_board_keys,
    resolve_board_key,
    validate_board_keys,
)

KEY = "k" * 40
DIGEST = hash_board_key(KEY)


def test_digest_is_sha256_hex() -> None:
    assert len(DIGEST) == 64
    assert DIGEST != KEY


def test_unset_means_no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(BOARD_KEYS_ENV, raising=False)
    assert parse_board_keys() == {}
    assert resolve_board_key(KEY) is None


def test_matching_key_resolves_to_its_person(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BOARD_KEYS_ENV, json.dumps({"jan": DIGEST}))
    assert resolve_board_key(KEY) == "jan"


@pytest.mark.parametrize("presented", ["", None, "wrong", KEY + "x", DIGEST])
def test_anything_else_resolves_to_nobody(
    monkeypatch: pytest.MonkeyPatch, presented: str | None
) -> None:
    """Presenting the digest itself must not work: only the key hashes to it."""
    monkeypatch.setenv(BOARD_KEYS_ENV, json.dumps({"jan": DIGEST}))
    assert resolve_board_key(presented) is None


def test_a_list_of_digests_supports_rotation() -> None:
    new = hash_board_key("n" * 40)
    keys = parse_board_keys(json.dumps({"jan": [DIGEST, new]}))
    assert resolve_board_key(KEY, keys) == "jan"
    assert resolve_board_key("n" * 40, keys) == "jan"


def test_comparison_is_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    import hmac

    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def spy(a: str, b: str) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    other = hash_board_key("o" * 40)
    keys = {"jan": [DIGEST], "mia": [other]}
    assert resolve_board_key(KEY, keys) == "jan"
    # Every configured digest is compared even after the first one matches.
    assert len(calls) == 2


@pytest.mark.parametrize(
    "raw",
    ["not json", "[]", json.dumps({"jan": "short"}), json.dumps({"jan": 5}),
     json.dumps({"jan": "z" * 64})],
)
def test_malformed_configuration_is_refused_without_echoing_values(raw: str) -> None:
    with pytest.raises(ValueError) as err:
        parse_board_keys(raw)
    assert "z" * 64 not in str(err.value)


def test_startup_check_names_the_unknown_person() -> None:
    with pytest.raises(ValueError, match="mia"):
        validate_board_keys({"jan": [DIGEST], "mia": [DIGEST]}, humans=["jan"])
    validate_board_keys({"jan": [DIGEST]}, humans=["jan"])
    validate_board_keys({}, humans=[])


def test_the_key_never_reaches_the_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(BOARD_KEYS_ENV, json.dumps({"jan": DIGEST}))
    with caplog.at_level(logging.DEBUG):
        resolve_board_key(KEY)
        resolve_board_key("nope")
    assert KEY not in caplog.text
