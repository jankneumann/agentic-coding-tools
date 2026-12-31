"""Replay policy registry (design D5).

Spec: effects-journal / Replay Policy Registry.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

P = ej.ReplayPolicy
SEED = {
    "git_push": P.VERIFY_THEN_SKIP,
    "pr_create": P.VERIFY_THEN_SKIP,
    "pr_merge": P.VERIFY_THEN_SKIP,
    "pr_update": P.REPLAYABLE,
    "deploy": P.NEVER_REPLAY,
    "teardown": P.NEVER_REPLAY,
    "issue_comment": P.NEVER_REPLAY,
    "coordinator_mutation": P.NEVER_REPLAY,
    "notification": P.NEVER_REPLAY,
}


def test_policies_are_ordered_least_to_most_strict() -> None:
    assert P.REPLAYABLE < P.VERIFY_THEN_SKIP < P.NEVER_REPLAY
    assert max(P.REPLAYABLE, P.NEVER_REPLAY) is P.NEVER_REPLAY


def test_policy_wire_names() -> None:
    assert [p.wire for p in P] == ["replayable", "verify_then_skip", "never_replay"]
    assert P.from_wire("verify_then_skip") is P.VERIFY_THEN_SKIP
    with pytest.raises(ej.EntryInvalid):
        P.from_wire("always")


@pytest.mark.parametrize(("kind", "policy"), sorted(SEED.items()))
def test_seed_catalog_policies(kind: str, policy: ej.ReplayPolicy) -> None:
    assert ej.DEFAULT_REGISTRY.policy_for(kind) is policy
    assert ej.DEFAULT_REGISTRY.knows(kind)


def test_seed_catalog_is_exactly_the_listed_kinds() -> None:
    assert dict(ej.DEFAULT_REGISTRY.kinds) == SEED


def test_unknown_kind_fails_closed() -> None:
    assert not ej.DEFAULT_REGISTRY.knows("send_fax")
    with pytest.raises(ej.UnknownEffectKind):
        ej.DEFAULT_REGISTRY.policy_for("send_fax")
    with pytest.raises(KeyError):
        ej.DEFAULT_REGISTRY.policy_for("send_fax")


def test_registering_an_additional_kind_returns_a_new_registry() -> None:
    extended = ej.DEFAULT_REGISTRY.with_kinds({"send_fax": P.NEVER_REPLAY})
    assert extended.policy_for("send_fax") is P.NEVER_REPLAY
    assert extended.policy_for("git_push") is P.VERIFY_THEN_SKIP
    assert not ej.DEFAULT_REGISTRY.knows("send_fax")


def test_with_kinds_can_override_a_seed_policy() -> None:
    stricter = ej.DEFAULT_REGISTRY.with_kinds({"pr_update": P.NEVER_REPLAY})
    assert stricter.policy_for("pr_update") is P.NEVER_REPLAY
    assert ej.DEFAULT_REGISTRY.policy_for("pr_update") is P.REPLAYABLE


def test_registry_is_immutable() -> None:
    with pytest.raises(TypeError):
        ej.DEFAULT_REGISTRY.kinds["send_fax"] = P.REPLAYABLE  # type: ignore[index]
    source = {"a_kind": P.REPLAYABLE}
    registry = ej.EffectKindRegistry(source)
    source["a_kind"] = P.NEVER_REPLAY
    assert registry.policy_for("a_kind") is P.REPLAYABLE


@pytest.mark.parametrize(
    "kinds",
    [{"Bad-Kind": P.REPLAYABLE}, {"ok_kind": "replayable"}, {"ok_kind": 2}],
)
def test_registry_rejects_invalid_entries(kinds: dict) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.EffectKindRegistry(kinds)
