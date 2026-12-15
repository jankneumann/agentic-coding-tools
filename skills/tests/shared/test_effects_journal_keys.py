"""Identity: operation digest, idempotency key and effect scope (design D2, D3).

Spec: effects-journal / Deterministic Idempotency Keys.
"""

from __future__ import annotations

import ast
import inspect
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
PAYLOAD = {"head": "openspec/demo-change", "base": "main"}

# Pinned so an accidental change of the canonical encoding (separators, key
# order, ASCII escaping, tuple order or key version) fails loudly.
GOLDEN_DIGEST = "sha256:b3b2944f400b569ca063d6b4e91dc80b6e05894309dbc858bfdebeb88d0afa53"
GOLDEN_KEY = "ek1_90a64a411223e33e0495b36c1c8693e8420132312596c5348dfa1dcb174d5464"


def test_operation_digest_is_sha256_of_canonical_json() -> None:
    digest = ej.operation_digest(PAYLOAD)
    assert digest.startswith("sha256:") and len(digest) == len("sha256:") + 64
    assert digest == ej.operation_digest({"base": "main", "head": "openspec/demo-change"})


def test_golden_digest_and_key() -> None:
    digest = ej.operation_digest(PAYLOAD)
    assert digest == GOLDEN_DIGEST
    assert ej.effect_key(SCOPE, "pr_create", "openspec/demo-change", digest) == GOLDEN_KEY


def test_key_has_version_prefix_and_hex_body() -> None:
    key = ej.effect_key(SCOPE, "pr_create", "t", ej.operation_digest({}))
    assert key.startswith("ek1_")
    assert len(key) == 68 and all(c in "0123456789abcdef" for c in key[4:])
    assert ej.KEY_VERSION == 1


_CHILD = textwrap.dedent(
    """
    import os, sys, time
    sys.path.insert(0, sys.argv[1])
    time.time = lambda: float(sys.argv[2])
    import effects_journal as ej
    scope = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
    digest = ej.operation_digest({"body": "hello", "occurrence": 1})
    print(ej.effect_key(scope, "issue_comment", "issue:42", digest), os.getpid(), os.getcwd())
    """
)


def test_same_inputs_give_the_same_key_across_processes(tmp_path: Path) -> None:
    outputs = []
    for index, (tz, fake_now) in enumerate((("UTC", "1000"), ("Asia/Tokyo", "2000000000"))):
        cwd = tmp_path / f"cwd{index}"
        cwd.mkdir()
        env = dict(os.environ, TZ=tz)
        proc = subprocess.run(
            [sys.executable, "-c", _CHILD, str(SHARED), fake_now],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.append(proc.stdout.split())
    (key_a, pid_a, cwd_a), (key_b, pid_b, cwd_b) = outputs
    assert pid_a != pid_b and cwd_a != cwd_b
    assert key_a == key_b


_FORBIDDEN_MODULES = {"time", "datetime", "uuid", "random", "socket", "secrets"}
_FORBIDDEN_ATTRS = {"getpid", "getppid", "getcwd", "urandom", "gethostname", "now", "today"}


def _key_path_functions() -> list[str]:
    """``operation_digest``, ``effect_key`` and every module function they reach."""
    tree = ast.parse(Path(ej.__file__).read_text())
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    seen: list[str] = []
    todo = ["operation_digest", "effect_key"]
    while todo:
        name = todo.pop()
        if name in seen or name not in functions:
            continue
        seen.append(name)
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                todo.append(node.func.id)
    return seen


def test_key_path_contains_no_wall_clock_component() -> None:
    names = _key_path_functions()
    assert {"operation_digest", "effect_key"} <= set(names)
    tree = ast.parse(Path(ej.__file__).read_text())
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    for name in names:
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Name):
                assert node.id not in _FORBIDDEN_MODULES, f"{name} references {node.id}"
            if isinstance(node, ast.Attribute):
                assert node.attr not in _FORBIDDEN_ATTRS, f"{name} references .{node.attr}"


def test_distinct_comment_bodies_on_one_issue_get_distinct_keys() -> None:
    a = ej.effect_key(SCOPE, "issue_comment", "issue:42", ej.operation_digest({"body": "a"}))
    b = ej.effect_key(SCOPE, "issue_comment", "issue:42", ej.operation_digest({"body": "b"}))
    assert a != b


def test_successive_pushes_to_one_ref_get_distinct_keys() -> None:
    target = "origin refs/heads/openspec/demo-change"
    a = ej.effect_key(SCOPE, "git_push", target, ej.operation_digest({"sha": "1" * 40}))
    b = ej.effect_key(SCOPE, "git_push", target, ej.operation_digest({"sha": "2" * 40}))
    assert a != b


def test_payload_discriminator_separates_identical_intended_effects() -> None:
    first = ej.operation_digest({"body": "same", "occurrence": 1})
    second = ej.operation_digest({"body": "same", "occurrence": 2})
    assert first != second


def test_each_tuple_component_changes_the_key() -> None:
    digest = ej.operation_digest(PAYLOAD)
    base = ej.effect_key(SCOPE, "pr_create", "t", digest)
    variants = [
        ej.effect_key(ej.EffectScope("other-change", "SUBMIT_PR", 7), "pr_create", "t", digest),
        ej.effect_key(ej.EffectScope("demo-change", "IMPLEMENT", 7), "pr_create", "t", digest),
        ej.effect_key(ej.EffectScope("demo-change", "SUBMIT_PR", 8), "pr_create", "t", digest),
        ej.effect_key(SCOPE, "pr_merge", "t", digest),
        ej.effect_key(SCOPE, "pr_create", "u", digest),
        ej.effect_key(SCOPE, "pr_create", "t", ej.operation_digest({})),
    ]
    assert base not in variants
    assert len(set(variants)) == len(variants)


def test_retry_of_the_same_effect_reuses_its_key() -> None:
    first = ej.effect_key(SCOPE, "pr_create", "t", ej.operation_digest(dict(PAYLOAD)))
    second = ej.effect_key(SCOPE, "pr_create", "t", ej.operation_digest(dict(PAYLOAD)))
    assert first == second


@pytest.mark.parametrize(
    "payload",
    [
        {"ratio": 0.5},
        {"nested": {"values": [1, 2, 3.0]}},
        {"nan": float("nan")},
    ],
)
def test_floating_point_payload_is_rejected(payload: dict) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.operation_digest(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {1: "non-string key"},
        {"tuple": (1, 2)},
        {"bytes": b"x"},
        {"set": {1}},
    ],
)
def test_non_json_payload_values_are_rejected(payload: dict) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.operation_digest(payload)


def test_payload_must_be_a_mapping() -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.operation_digest(["not", "a", "mapping"])  # type: ignore[arg-type]


def test_allowed_payload_value_types_hash() -> None:
    digest = ej.operation_digest(
        {"s": "é", "i": -3, "b": True, "n": None, "l": [1, "x", False], "d": {"k": [None]}}
    )
    assert digest.startswith("sha256:")


def _write_loop_state(path: Path, **fields: object) -> None:
    state = {"change_id": "demo-change", "current_phase": "SUBMIT_PR", "total_iterations": 7}
    state.update(fields)
    path.write_text(json.dumps(state, indent=2) + "\n")


def test_scope_from_loop_state_matches_the_projection_key(tmp_path: Path) -> None:
    state_path = tmp_path / "loop-state.json"
    _write_loop_state(state_path)
    before = state_path.read_bytes()
    mtime = state_path.stat().st_mtime_ns

    scope = ej.EffectScope.from_loop_state(state_path)

    assert scope == ej.EffectScope("demo-change", "SUBMIT_PR", 7)
    assert state_path.read_bytes() == before
    assert state_path.stat().st_mtime_ns == mtime


def test_scope_from_loop_state_accepts_a_string_path(tmp_path: Path) -> None:
    state_path = tmp_path / "loop-state.json"
    _write_loop_state(state_path, current_phase="ESCALATE", total_iterations=0)
    assert ej.EffectScope.from_loop_state(str(state_path)).phase == "ESCALATE"


@pytest.mark.parametrize(
    "fields",
    [
        {"total_iterations": -1},
        {"total_iterations": True},
        {"total_iterations": "7"},
        {"current_phase": "submit_pr"},
        {"change_id": None},
    ],
)
def test_scope_from_invalid_loop_state_is_rejected(tmp_path: Path, fields: dict) -> None:
    state_path = tmp_path / "loop-state.json"
    _write_loop_state(state_path, **fields)
    with pytest.raises(ej.EntryInvalid):
        ej.EffectScope.from_loop_state(state_path)


def test_scope_from_non_object_loop_state_is_rejected(tmp_path: Path) -> None:
    state_path = tmp_path / "loop-state.json"
    state_path.write_text("[]\n")
    with pytest.raises(ej.EntryInvalid):
        ej.EffectScope.from_loop_state(state_path)


def test_standalone_scope_for_skills_without_loop_state() -> None:
    scope = ej.EffectScope.standalone("demo-change", "cleanup-feature")
    assert scope == ej.EffectScope("demo-change", "skill:cleanup-feature", 0)


@pytest.mark.parametrize(
    ("change_id", "phase", "sequence"),
    [
        ("Demo", "SUBMIT_PR", 0),
        ("demo", "submit", 0),
        ("demo", "skill:Cleanup", 0),
        ("demo", "SUBMIT_PR", -1),
        ("demo", "SUBMIT_PR", True),
    ],
)
def test_scope_fields_are_validated(change_id: str, phase: str, sequence: int) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.EffectScope(change_id, phase, sequence)


def test_identity_functions_are_documented_in_the_module() -> None:
    assert inspect.getdoc(ej.effect_key)
    assert inspect.getdoc(ej.operation_digest)
