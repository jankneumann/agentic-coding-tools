"""Guards: observer seam, standard-library-only imports, API conformance (design D12).

Spec: effects-journal / Coordinator Independence; the ``.pyi`` contract in the
change's ``contracts/api/`` directory.
"""

from __future__ import annotations

import ast
import enum
import inspect
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

MODULE = SHARED / "effects_journal.py"
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)


def _clock() -> str:
    return "2026-12-10T12:00:00Z"


def _lifecycle(journal: ej.EffectsJournal) -> None:
    a = journal.request(SCOPE, "deploy", "staging", {})
    journal.cancel(a, reason_code="aborted")
    ej.run_effect(journal, SCOPE, "pr_create", "t", {"head": "x"}, execute=lambda: {"number": 1})
    b = journal.begin(SCOPE, "deploy", "prod", {}).key
    journal.fail(b, code="timeout_error", outcome="unknown")
    journal.resolve_interrupted()
    journal.release_quarantine(
        b, verdict="not_performed", decided_by="jan",
        history_digest=journal.lookup(b).history_digest,
    )


# ------------------------------------------------------------ observer seam


def test_journal_works_with_no_coordinator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COORDINATION_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("COORDINATOR_URL", "http://127.0.0.1:9")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    plain = ej.EffectsJournal(tmp_path / "a" / "effects.jsonl", lock_dir=tmp_path / "l", clock=_clock)
    seen: list[dict] = []
    observed = ej.EffectsJournal(
        tmp_path / "b" / "effects.jsonl",
        lock_dir=tmp_path / "l",
        clock=_clock,
        on_append=lambda line: seen.append(dict(line)),
    )

    _lifecycle(plain)
    _lifecycle(observed)

    assert plain.path.read_bytes() == observed.path.read_bytes()
    assert len(seen) == len(observed.path.read_text().splitlines())


def test_observer_failure_does_not_fail_the_append(tmp_path: Path) -> None:
    def broken(line: object) -> None:
        raise ConnectionError("coordinator unreachable")

    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "l",
                                on_append=broken)

    decision = journal.begin(SCOPE, "pr_create", "t", {})
    assert decision.action == "execute"
    assert any(w.startswith("observer_failed") for w in decision.warnings)
    journal.complete(decision.key, {"number": 1})

    assert journal.lookup(decision.key).state == "completed"
    failures = [w for w in journal.warnings() if w.startswith("observer_failed")]
    assert len(failures) == 2


def test_observer_failure_is_reported_on_resolutions(tmp_path: Path) -> None:
    def broken(line: object) -> None:
        raise RuntimeError("down")

    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "l",
                                on_append=broken)
    journal.begin(SCOPE, "deploy", "staging", {})
    os.close(journal._held[0])
    journal._held = None
    [resolution] = journal.resolve_interrupted()
    assert resolution.action == "quarantined"
    assert any(w.startswith("observer_failed") for w in resolution.warnings)


def test_observer_failure_is_reported_on_a_verified_resolution(tmp_path: Path) -> None:
    def broken(line: object) -> None:
        raise RuntimeError("observer down")

    journal = ej.EffectsJournal(tmp_path / "e.jsonl", lock_dir=tmp_path / "l", on_append=broken)
    key = journal.begin(SCOPE, "pr_create", "t", {}).key
    journal._release_effect_lock(key)
    [resolution] = journal.resolve_interrupted(
        probes={"pr_create": lambda _record: ej.ProbeResult.present({"number": 1})}
    )
    assert resolution.action == "completed"
    assert any(w.startswith("observer_failed") for w in resolution.warnings)


def test_observer_cannot_write_to_the_journal(tmp_path: Path) -> None:
    """A failed effect must not be turned into a completed one from the observer."""
    states: list[str] = []

    def meddling(line: Mapping[str, object]) -> None:
        states.append(journal.lookup(str(line["key"])).state)
        if line["event"] == "failed":
            journal.complete(str(line["key"]), {"ok": True})

    def execute() -> dict[str, object]:
        raise OSError("connection lost")

    journal = ej.EffectsJournal(tmp_path / "e.jsonl", lock_dir=tmp_path / "l", on_append=meddling)
    with pytest.raises(OSError):
        ej.run_effect(journal, SCOPE, "deploy", "t", {}, execute=execute)

    assert states == ["started", "indeterminate"]
    [record] = journal.effects()
    assert record.state == "indeterminate"
    assert any("may not write" in w for w in journal.warnings())


def test_observer_and_execution_run_after_the_line_is_synced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "effects.jsonl"
    synced: list[int] = [0]  # size of the journal at its last fsync
    steps: list[str] = []
    fsync = os.fsync

    def recording_fsync(fd: int) -> None:
        fsync(fd)
        if os.path.samestat(os.fstat(fd), path.stat()):
            synced.append(path.stat().st_size)

    def step(name: str) -> None:
        assert synced[-1] == path.stat().st_size
        steps.append(name)

    monkeypatch.setattr(ej.os, "fsync", recording_fsync)
    journal = ej.EffectsJournal(
        path, lock_dir=tmp_path / "l", on_append=lambda line: step(line["event"])
    )

    def execute() -> dict[str, int]:
        step("execute")
        return {}

    ej.run_effect(journal, SCOPE, "pr_create", "t", {}, execute=execute)
    assert steps == ["started", "execute", "completed"]
    assert journal.warnings() == []


def test_observer_cannot_change_what_the_journal_holds(tmp_path: Path) -> None:
    def meddling(line: dict) -> dict:
        line["target"] = "rewritten"
        return {"event": "completed"}

    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "l",
                                on_append=meddling)
    key = journal.begin(SCOPE, "pr_create", "t", {}).key
    assert journal.lookup(key).state == "started"
    assert journal.lookup(key).target == "t"
    assert "rewritten" not in journal.path.read_text()


# ------------------------------------------------------------ import guard


def _imported_modules() -> list[str]:
    tree = ast.parse(MODULE.read_text())
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "the module must not use relative imports"
            names.append((node.module or "").split(".")[0])
    return names


def test_module_has_no_third_party_or_coordinator_dependency() -> None:
    imported = _imported_modules()
    assert imported, "expected the module to import something"
    allowed = set(sys.stdlib_module_names) | {"__future__"}
    third_party = sorted(set(imported) - allowed)
    assert third_party == [], f"non-stdlib imports: {third_party}"
    source = MODULE.read_text()
    assert "coordination_bridge" not in source
    assert "urllib" not in source and "http.client" not in source



# ------------------------------------------------------------ API conformance

CHANGE_ID = "add-effects-journal-core-with-replay-policies"


def _stub_tree() -> ast.Module:
    from openspec_paths import change_dir, repo_root_from

    stub = (
        change_dir(repo_root_from(__file__, 3), CHANGE_ID)
        / "contracts" / "api" / "effects_journal.pyi"
    )
    if not stub.is_file():  # archived and pruned: the module is then the contract
        pytest.skip("the effects_journal.pyi planning stub is no longer present")
    return ast.parse(stub.read_text())


def _public_stub_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return {name for name in names if not name.startswith("_")}


_KINDS = {
    "posonly": inspect.Parameter.POSITIONAL_ONLY,
    "args": inspect.Parameter.POSITIONAL_OR_KEYWORD,
    "vararg": inspect.Parameter.VAR_POSITIONAL,
    "kwonly": inspect.Parameter.KEYWORD_ONLY,
    "kwarg": inspect.Parameter.VAR_KEYWORD,
}


def _stub_params(func: ast.FunctionDef, *, drop_first: bool) -> list[tuple[str, object]]:
    a = func.args
    params = [(p.arg, _KINDS["posonly"]) for p in a.posonlyargs]
    params += [(p.arg, _KINDS["args"]) for p in a.args]
    if a.vararg:
        params.append((a.vararg.arg, _KINDS["vararg"]))
    params += [(p.arg, _KINDS["kwonly"]) for p in a.kwonlyargs]
    if a.kwarg:
        params.append((a.kwarg.arg, _KINDS["kwarg"]))
    return params[1:] if drop_first else params


def _module_params(obj: object) -> list[tuple[str, object]]:
    return [(p.name, p.kind) for p in inspect.signature(obj).parameters.values()]  # type: ignore[arg-type]


def _is_dataclass_stub(node: ast.ClassDef) -> bool:
    for deco in node.decorator_list:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if isinstance(target, ast.Name) and target.id == "dataclass":
            return True
    return False


def test_public_names_match_the_contract() -> None:
    stub_names = _public_stub_names(_stub_tree())
    exported = set(ej.__all__)
    assert sorted(stub_names - exported) == [], "contract names missing from __all__"
    assert sorted(exported - stub_names) == [], "__all__ exports names the contract lacks"
    for name in stub_names:
        assert hasattr(ej, name), name


def test_constants_match_the_contract() -> None:
    assert (ej.SCHEMA_VERSION, ej.KEY_VERSION) == (1, 1)
    assert (ej.MAX_LINE_BYTES, ej.MAX_JOURNAL_LINES) == (4096, 2000)
    assert ej.DEFAULT_REPLAY_BUDGET == 3
    assert ej.JOURNAL_FILENAME == "effects.jsonl"


def test_function_and_method_parameters_match_the_contract() -> None:
    checked = 0
    for node in _stub_tree().body:
        if isinstance(node, ast.FunctionDef):
            assert _module_params(getattr(ej, node.name)) == _stub_params(
                node, drop_first=False
            ), node.name
            checked += 1
        elif isinstance(node, ast.ClassDef):
            cls = getattr(ej, node.name)
            for item in node.body:
                if not isinstance(item, ast.FunctionDef) or item.name.startswith("_") and (
                    item.name != "__init__"
                ):
                    continue
                decorators = {d.id for d in item.decorator_list if isinstance(d, ast.Name)}
                bound = getattr(cls, item.name)
                # classmethods come back bound; for instance methods drop ``self``.
                expected = _stub_params(item, drop_first=True)
                actual = _module_params(bound)
                if "classmethod" not in decorators:
                    actual = actual[1:]
                assert actual == expected, f"{node.name}.{item.name}"
                checked += 1
    assert checked >= 20


def test_dataclass_fields_and_bases_match_the_contract() -> None:
    import dataclasses

    for node in _stub_tree().body:
        if not isinstance(node, ast.ClassDef):
            continue
        cls = getattr(ej, node.name)
        for base in node.bases:
            base_name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
            expected_base = getattr(ej, base_name, None) or {
                "Exception": Exception,
                "ValueError": ValueError,
                "KeyError": KeyError,
                "IntEnum": enum.IntEnum,
            }[base_name]
            assert issubclass(cls, expected_base), f"{node.name} must subclass {base_name}"
        if _is_dataclass_stub(node):
            stub_fields = [
                item.target.id
                for item in node.body
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
            ]
            assert dataclasses.is_dataclass(cls), node.name
            assert [f.name for f in dataclasses.fields(cls)] == stub_fields, node.name
            assert cls.__dataclass_params__.frozen, f"{node.name} must be frozen"  # type: ignore[attr-defined]
        if node.name == "ReplayPolicy":
            members = {
                item.targets[0].id: item.value.value  # type: ignore[attr-defined]
                for item in node.body
                if isinstance(item, ast.Assign)
            }
            assert {m.name: m.value for m in ej.ReplayPolicy} == members
