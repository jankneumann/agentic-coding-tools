"""Gate.MERGE shows and records the head it authorizes (design D4).

The merge gate context carries the verified head SHA and its bookkeeping-stable
patch-id; an approved answer records them in ``goal_gate.evidence.verified_head``
so ``/cleanup-feature`` can refuse a head whose diff moved. Autopilot still
never merges: the gate parks under the default posture exactly as before.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

import autopilot
import runner
from shared.approval_gate import ApprovalGate

CHANGE = "demo"


class _Audit:
    def record(self, _record: dict[str, Any]) -> bool:
        return True


class _Coordinator:
    def request_approval(self, **_kwargs: Any) -> str:
        return "approval-1"

    def push_notification(self, **_kwargs: Any) -> bool:
        return False

    def check_approval(self, _approval_id: str) -> str:
        return "pending"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with ``main`` and a feature branch one code commit ahead."""
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "app.py").write_text("x = 1\n")
    _git(tmp_path, "add", "app.py")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", f"openspec/{CHANGE}")
    (tmp_path / "app.py").write_text("x = 2\n")
    _git(tmp_path, "commit", "-q", "-am", "feature")
    monkeypatch.chdir(tmp_path)

    def build(change_id: str, repo_root: Path) -> ApprovalGate:
        return ApprovalGate(
            coordinator=_Coordinator(),
            audit=_Audit(),
            agent_id=f"autopilot:{change_id}",
            repo_root=str(repo_root),
            sleep=lambda _s: None,
            marker_reader=autopilot.launch_marker_reader(change_id, repo_root),
        )

    monkeypatch.setattr(autopilot, "_build_gate_evaluator", build)
    return tmp_path


def _posture(root: Path, **gates: str) -> None:
    doc = {"schema_version": 1, "gates": {k: {"disposition": v} for k, v in gates.items()}}
    (root / "TRUST_POSTURE.md").write_text("---\n" + yaml.safe_dump(doc) + "---\n")


def _seed(root: Path) -> Path:
    state = autopilot.LoopState(change_id=CHANGE, current_phase="SUBMIT_PR")
    path = root / "openspec" / "changes" / CHANGE / "loop-state.json"
    autopilot.save_state(state, path)
    return path


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def test_verified_head_context_falls_back_to_local_main(repo: Path) -> None:
    context = autopilot.verified_head_context(CHANGE, repo)

    assert context["verified_head_sha"] == _git(repo, "rev-parse", "HEAD")
    assert context["verified_base"] == "main"
    assert len(context["verified_patch_id"]) == 40
    assert "verified_head_error" not in context


def test_bookkeeping_commit_keeps_the_patch_id(repo: Path) -> None:
    before = autopilot.verified_head_context(CHANGE, repo)
    _seed(repo)
    _git(repo, "add", "openspec")
    _git(repo, "commit", "-q", "-m", "chore: loop state")

    after = autopilot.verified_head_context(CHANGE, repo)

    assert after["verified_head_sha"] != before["verified_head_sha"]
    assert after["verified_patch_id"] == before["verified_patch_id"]


def test_authorization_survives_a_bookkeeping_commit(repo: Path) -> None:
    """What the gate records must satisfy the check cleanup runs before merging."""
    merge_evidence = autopilot._load_merge_evidence()
    recorded = autopilot.verified_head_from_context(autopilot.verified_head_context(CHANGE, repo))
    _seed(repo)
    _git(repo, "add", "openspec")
    _git(repo, "commit", "-q", "-m", "chore: loop state")
    live = merge_evidence.head_evidence(repo, "main", "HEAD", CHANGE)

    verdict = merge_evidence.check_evidence(
        recorded,
        live["head_sha"],
        merge_evidence.PinnedRevision(
            head_sha=live["head_sha"],
            merge_base_sha=live["merge_base_sha"],
            patch_id=live["patch_id"],
        ),
    )

    assert verdict == {"status": "match", "currency": "rebased", "reason": None}


def test_verified_head_context_reports_errors_instead_of_raising(tmp_path: Path) -> None:
    context = autopilot.verified_head_context(CHANGE, tmp_path)

    assert set(context) == {"verified_head_error"}


def test_record_merge_authorization_stores_verified_head() -> None:
    state = autopilot.LoopState(change_id=CHANGE, current_phase="SUBMIT_PR")
    head = {"head_sha": "a" * 40, "patch_id": "b" * 40, "base": "main", "bound_at": "t"}

    autopilot.record_merge_authorization(state, "https://example.test/pr/7", verified_head=head)

    evidence = state.goal_gate["evidence"]
    assert evidence["merge_authorized"] is True
    assert evidence["verified_head"] == head


def test_record_merge_authorization_without_evidence_is_unchanged() -> None:
    state = autopilot.LoopState(change_id=CHANGE, current_phase="SUBMIT_PR")
    autopilot.record_merge_authorization(state, None)
    assert state.goal_gate["evidence"] == {"merge_authorized": True, "pr_url": None}


@pytest.mark.parametrize("posture", [None, "block"])
def test_merge_gate_parks_with_the_head_and_approval_records_it(
    repo: Path, posture: str | None,
) -> None:
    if posture is not None:
        _posture(repo, merge=posture)
    path = _seed(repo)
    head_sha = _git(repo, "rev-parse", "HEAD")

    rc = runner.main([
        "gate-check", CHANGE, "--gate", "merge",
        "--context", "pr_url=https://example.test/pr/7",
    ])

    # The human merge gate is unchanged: nothing proceeds without an answer.
    assert rc == 0
    pending = _read(path)["pending_gate"]
    assert pending["gate"] == "merge"
    assert pending["context"]["verified_head_sha"] == head_sha
    patch_id = pending["context"]["verified_patch_id"]

    pending["edge"] = {"outcome": "created", "target": "DONE"}
    state = _read(path)
    state["pending_gate"] = pending
    path.write_text(json.dumps(state))

    rc = runner.main(["gate-answer", CHANGE, "--gate", "merge", "--decision", "approved"])

    assert rc == 0
    evidence = _read(path)["goal_gate"]["evidence"]
    assert evidence["merge_authorized"] is True
    assert evidence["verified_head"]["head_sha"] == head_sha
    assert evidence["verified_head"]["patch_id"] == patch_id
    assert evidence["verified_head"]["base"] == "main"


def test_caller_supplied_head_is_not_recomputed(repo: Path) -> None:
    _posture(repo, merge="block")
    path = _seed(repo)

    rc = runner.main([
        "gate-check", CHANGE, "--gate", "merge",
        "--context", "verified_head_sha=" + "c" * 40,
    ])

    assert rc == 0
    context = _read(path)["pending_gate"]["context"]
    assert context["verified_head_sha"] == "c" * 40
    assert "verified_patch_id" not in context


def test_in_process_submit_pr_parks_on_merge_with_evidence(repo: Path) -> None:
    _posture(repo, merge="block", pr_creation="auto")
    path = _seed(repo)
    state = autopilot.load_state(path)
    session = autopilot._GateSession(change_id=CHANGE, state_path=path, repo_root=repo)

    autopilot._phase_submit_pr(state, lambda _s: "created", session)

    assert state.pending_gate["gate"] == "merge"
    assert state.pending_gate["context"]["verified_head_sha"] == _git(repo, "rev-parse", "HEAD")
    assert state.goal_gate is None


class _ApprovingCoordinator(_Coordinator):
    """A human answers the notify_with_timeout approval inside the window."""

    def check_approval(self, _approval_id: str) -> str:
        return "approved"


def _approving_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def build(change_id: str, repo_root: Path) -> ApprovalGate:
        return ApprovalGate(
            coordinator=_ApprovingCoordinator(),
            audit=_Audit(),
            agent_id=f"autopilot:{change_id}",
            repo_root=str(repo_root),
            sleep=lambda _s: None,
            marker_reader=autopilot.launch_marker_reader(change_id, repo_root),
        )

    monkeypatch.setattr(autopilot, "_build_gate_evaluator", build)


def _notify_posture(root: Path) -> None:
    doc = {
        "schema_version": 1,
        "gates": {
            "merge": {
                "disposition": "notify_with_timeout",
                "timeout_seconds": 60,
                "default_action": "block",
            }
        },
    }
    (root / "TRUST_POSTURE.md").write_text("---\n" + yaml.safe_dump(doc) + "---\n")


def test_synchronous_merge_approval_records_the_verified_head(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An approval returned during gate-check is the authorization: no gate-answer follows."""
    _notify_posture(repo)
    _approving_gate(monkeypatch)
    path = _seed(repo)
    expected = autopilot.verified_head_context(CHANGE, repo)

    rc = runner.main([
        "gate-check", CHANGE, "--gate", "merge",
        "--context", "pr_url=https://example.test/pr/7",
    ])

    assert rc == runner.EXIT_NO_PENDING_GATE
    state = _read(path)
    assert state["pending_gate"] is None
    evidence = state["goal_gate"]["evidence"]
    assert evidence["merge_authorized"] is True
    assert evidence["pr_url"] == "https://example.test/pr/7"
    assert evidence["verified_head"]["head_sha"] == expected["verified_head_sha"]
    assert evidence["verified_head"]["patch_id"] == expected["verified_patch_id"]


def test_reevaluated_merge_approval_records_the_verified_head(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A parked merge gate that a later gate-check re-evaluates to approved records it too."""
    _posture(repo, merge="block")
    path = _seed(repo)
    assert runner.main([
        "gate-check", CHANGE, "--gate", "merge",
        "--context", "pr_url=https://example.test/pr/7",
    ]) == 0
    head = _read(path)["pending_gate"]["context"]["verified_head_sha"]

    _notify_posture(repo)
    _approving_gate(monkeypatch)
    rc = runner.main(["gate-check", CHANGE, "--gate", "merge"])

    assert rc == runner.EXIT_NO_PENDING_GATE
    evidence = _read(path)["goal_gate"]["evidence"]
    assert evidence["merge_authorized"] is True
    assert evidence["verified_head"]["head_sha"] == head
