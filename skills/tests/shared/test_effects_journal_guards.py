"""Guards: observer seam, standard-library-only imports, API conformance (design D12).

Spec: effects-journal / Coordinator Independence; the ``.pyi`` contract in the
change's ``contracts/api/`` directory.
"""

from __future__ import annotations

import ast
import json
import os
import sys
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
    journal.release_quarantine(b, verdict="not_performed", decided_by="jan")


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


def test_observer_runs_after_durability(tmp_path: Path) -> None:
    path = tmp_path / "effects.jsonl"
    checks: list[bool] = []

    def observer(line: object) -> None:
        on_disk = [json.loads(raw) for raw in path.read_text().splitlines()]
        checks.append(dict(line) in on_disk)  # type: ignore[call-overload]

    journal = ej.EffectsJournal(path, lock_dir=tmp_path / "l", on_append=observer)
    ej.run_effect(journal, SCOPE, "pr_create", "t", {}, execute=lambda: {})
    assert checks == [True, True]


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

