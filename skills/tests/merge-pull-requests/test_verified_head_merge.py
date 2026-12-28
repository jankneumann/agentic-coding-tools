"""merge_pr refuses a head whose diff differs from the one Gate.MERGE authorized.

Gate.MERGE evidence (``goal_gate.evidence.verified_head`` in the change's
``loop-state.json``) names the head SHA and patch-id a human authorized. A
rebase that keeps the diff merges, pinned to the live head; a new diff refuses,
and neither ``--force`` nor ``--force-approval`` overrides that.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import merge_pr as merge_pr_module  # noqa: E402
from merge_evidence import diff_patch_id  # noqa: E402

CHANGE = "demo-change"
AUTHORIZED = "a" * 40
REBASED = "b" * 40

DIFF = """\
diff --git a/app.py b/app.py
index 1111111..2222222 100644
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
 def f():
-    return 1
+    return 2
"""

OTHER_DIFF = DIFF.replace("return 2", "return 3")


def _validation(head_sha: str) -> dict:
    return {
        "pr_number": 7, "state": "OPEN", "merged": False, "title": "t",
        "branch": "feature", "head_sha": head_sha, "base_branch": "main",
        "is_draft": False, "is_fork": False, "mergeable": "MERGEABLE",
        "has_conflicts": False, "check_summary": "passing",
        "checks_passing": True, "checks_pending": False, "checks_failed": [],
        "review_decision": "APPROVED", "approved": True,
        "approval_required": False, "pending_reviewers": [],
        "approval_may_be_stale": False, "can_merge": True,
    }


def _write_loop_state(tmp_path: Path, evidence: dict | None) -> Path:
    state: dict = {"change_id": CHANGE, "goal_gate": {"evidence": {}}}
    if evidence is not None:
        state["goal_gate"]["evidence"]["verified_head"] = evidence
    path = tmp_path / "loop-state.json"
    path.write_text(json.dumps(state))
    return path


@pytest.fixture
def pr(monkeypatch: pytest.MonkeyPatch) -> dict:
    """A live PR whose head and diff each test sets; records merge calls."""
    live = {"head": REBASED, "diff": DIFF, "merges": [], "diff_calls": 0}

    def fake_diff(_n: int) -> str:
        live["diff_calls"] += 1
        return live["diff"]

    def fake_merge(pr_number, strategy, is_fork, *, branch="", expected_head_sha=None):
        live["merges"].append(expected_head_sha)
        return {"action": "merge", "success": True, "pr_number": pr_number}

    monkeypatch.setattr(merge_pr_module, "capture_head", lambda: {"branch": "main", "sha": "c" * 40})
    monkeypatch.setattr(merge_pr_module, "validate_pr", lambda _n: _validation(live["head"]))
    monkeypatch.setattr(merge_pr_module, "_pr_diff", fake_diff)
    monkeypatch.setattr(merge_pr_module, "_try_merge", fake_merge)
    monkeypatch.setattr(merge_pr_module, "_record_merge_event", lambda *a, **k: None)
    return live


def _evidence() -> dict:
    return {
        "head_sha": AUTHORIZED,
        "patch_id": diff_patch_id(DIFF, CHANGE),
        "base": "d" * 40,
        "bound_at": "2026-12-01T00:00:00Z",
    }


@pytest.mark.parametrize("flags", [{}, {"force": True}, {"force_approval": True}])
def test_changed_diff_refuses_even_with_force(tmp_path: Path, pr: dict, flags: dict) -> None:
    pr["diff"] = OTHER_DIFF
    loop_state = _write_loop_state(tmp_path, _evidence())

    result = merge_pr_module.merge_pr(7, "rebase", loop_state=str(loop_state), **flags)

    assert result["success"] is False
    assert result["reason"].startswith("verified head mismatch")
    assert result["verified_head"]["status"] == "mismatch"
    assert pr["merges"] == []


def test_changed_diff_dry_run_would_not_merge(tmp_path: Path, pr: dict) -> None:
    pr["diff"] = OTHER_DIFF
    loop_state = _write_loop_state(tmp_path, _evidence())

    result = merge_pr_module.merge_pr(7, "rebase", dry_run=True, loop_state=str(loop_state))

    assert result["would_merge"] is False
    assert result["verified_head"]["status"] == "mismatch"


def test_rebased_head_with_same_diff_merges_pinned_to_live_head(tmp_path: Path, pr: dict) -> None:
    loop_state = _write_loop_state(tmp_path, _evidence())

    result = merge_pr_module.merge_pr(7, "rebase", loop_state=str(loop_state))

    assert result["success"] is True
    assert result["verified_head"]["status"] == "match"
    assert result["verified_head"]["currency"] == "rebased"
    assert pr["merges"] == [REBASED]


def test_unchanged_head_pins_without_reading_the_diff(tmp_path: Path, pr: dict) -> None:
    pr["head"] = AUTHORIZED
    loop_state = _write_loop_state(tmp_path, _evidence())

    result = merge_pr_module.merge_pr(7, "rebase", loop_state=str(loop_state))

    assert result["verified_head"]["currency"] == "current"
    assert pr["merges"] == [AUTHORIZED]
    assert pr["diff_calls"] == 0


def test_missing_evidence_is_absent_and_merges_as_before(tmp_path: Path, pr: dict) -> None:
    loop_state = _write_loop_state(tmp_path, None)

    result = merge_pr_module.merge_pr(7, "rebase", loop_state=str(loop_state))

    assert result["success"] is True
    assert result["verified_head"]["status"] == "absent"
    assert pr["merges"] == [None]


def test_no_loop_state_is_absent(pr: dict) -> None:
    result = merge_pr_module.merge_pr(7, "rebase")
    assert result["verified_head"] == {"status": "absent", "loop_state": None}
    assert pr["merges"] == [None]


def test_unreadable_loop_state_refuses(tmp_path: Path, pr: dict) -> None:
    loop_state = tmp_path / "loop-state.json"
    loop_state.write_text("{not json")

    result = merge_pr_module.merge_pr(7, "rebase", force=True, loop_state=str(loop_state))

    assert result["success"] is False
    assert "unreadable" in result["reason"]
    assert pr["merges"] == []


def test_loop_state_defaults_to_the_validation_reports_directory(
    tmp_path: Path, pr: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pr["diff"] = OTHER_DIFF
    _write_loop_state(tmp_path, _evidence())
    report = tmp_path / "validation-report.md"
    report.write_text("# report\n")
    monkeypatch.setattr(merge_pr_module, "_check_pre_merge_gate", lambda *a, **k: None)

    result = merge_pr_module.merge_pr(7, "rebase", validation_report=str(report))

    assert result["success"] is False
    assert result["verified_head"]["loop_state"] == str(tmp_path / "loop-state.json")


def test_cli_exposes_loop_state(tmp_path: Path, pr: dict, monkeypatch, capsys) -> None:
    pr["diff"] = OTHER_DIFF
    loop_state = _write_loop_state(tmp_path, _evidence())
    monkeypatch.setattr(merge_pr_module, "check_gh", lambda: None)
    monkeypatch.setattr(
        sys, "argv",
        ["merge_pr.py", "merge", "7", "--strategy", "rebase", "--loop-state", str(loop_state)],
    )
    merge_pr_module.main()
    out = json.loads(capsys.readouterr().out)
    assert out["verified_head"]["status"] == "mismatch"
