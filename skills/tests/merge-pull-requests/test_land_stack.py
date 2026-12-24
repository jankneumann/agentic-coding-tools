"""``execute_plan.py --land-stack`` merges the verified prefix and nothing else.

Acceptance: given a stack whose third node lacks a valid verdict, the merge
plan lands only the first two nodes and reports the third as blocked with its
reason. Stack mode must never review or merge the blocked node.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
TESTS = Path(__file__).resolve().parent
for path in (SCRIPTS, SCRIPTS / "tests", TESTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import execute_plan  # noqa: E402
from execute_plan import STACK_NO_DISPATCH_ERROR, land_stack  # noqa: E402
from plan_storage import FilePlanStore  # noqa: E402
from test_execute_plan import dependencies, passing_status, persisted_plan  # noqa: E402
from test_stack_prefix import HEADS, MOVED, revision, stack_plan, verdict  # noqa: E402
from verdict_binding import patch_id_from_diff  # noqa: E402


class Recorder:
    def __init__(self) -> None:
        self.reviewed: list[int] = []
        self.merged: list[int] = []
        self.status: list[int] = []

    def deps(self, **overrides):
        def live(pr: int) -> dict:
            self.status.append(pr)
            return passing_status(head_sha=HEADS[pr])

        def merge(pr, _strategy, head, _waiver):
            assert head == HEADS[pr]
            self.merged.append(pr)
            return {"success": True, "status": "merged"}

        values = {
            "get_live_status": live,
            "merge": merge,
            "review_vendor": lambda pr, *_rest: self.reviewed.append(pr) or pytest.fail(
                f"stack mode dispatched a review for #{pr}"
            ),
        }
        values.update(overrides)
        return dependencies(**values)


def _third_unverified(tmp_path: Path) -> Path:
    return persisted_plan(
        tmp_path,
        stack_plan({10: verdict(HEADS[10]), 11: verdict(HEADS[11]), 12: None}),
    )


# Scenario ID: merge-pull-requests.stack-prefix-third-unverified
def test_first_two_merge_and_the_third_is_never_reviewed_or_merged(tmp_path: Path) -> None:
    path = _third_unverified(tmp_path)
    recorder = Recorder()

    result = land_stack(
        path, 12, approve_gate=True, dependencies=recorder.deps(), claim_id="stack-1",
    )

    assert result["landed"] == [10, 11]
    assert recorder.merged == [10, 11]
    assert recorder.reviewed == []
    assert result["blocked"] == {
        "pr": 12,
        "reason": "no vendor review result and no review waiver recorded",
    }
    states = {node["pr"]: node["state"] for node in FilePlanStore(path).load()["nodes"]}
    assert states[10]["outcome"] == states[11]["outcome"] == "merged"
    assert states[12]["outcome"] == "pending"


def test_dry_run_merges_nothing(tmp_path: Path) -> None:
    path = _third_unverified(tmp_path)
    recorder = Recorder()

    result = land_stack(path, 12, dry_run=True, dependencies=recorder.deps())

    assert result["dry_run"] is True
    assert [entry["pr"] for entry in result["land"]] == [10, 11]
    assert result["landed"] == []
    assert recorder.merged == []
    assert all(node["state"]["outcome"] == "pending" for node in FilePlanStore(path).load()["nodes"])


def test_unreached_nodes_are_never_queried(tmp_path: Path) -> None:
    path = persisted_plan(tmp_path, stack_plan({10: None, 11: verdict(HEADS[11])}))
    recorder = Recorder()

    result = land_stack(path, 12, dry_run=True, dependencies=recorder.deps())

    assert result["blocked"]["pr"] == 10
    assert recorder.status == [10]


# Scenario ID: merge-pull-requests.stack-prefix-execution-stops
def test_a_prefix_node_that_does_not_merge_stops_the_walk(tmp_path: Path) -> None:
    path = _third_unverified(tmp_path)
    recorder = Recorder()

    def merge(pr, _strategy, _head, _waiver):
        recorder.merged.append(pr)
        return {"success": False, "reason": "merge queue rejected"}

    result = land_stack(
        path, 12, approve_gate=True, dependencies=recorder.deps(merge=merge), claim_id="stack-2",
    )

    assert recorder.merged == [10]
    assert result["landed"] == []
    assert result["blocked"]["pr"] == 10
    assert result["blocked"]["reason"] == "merge queue rejected"
    assert result["unreached"] == [
        {"pr": 11, "reason": "blocked below by #10"},
        {"pr": 12, "reason": "blocked below by #10"},
    ]


def test_a_verdict_that_goes_stale_during_the_walk_blocks_without_dispatch(
    tmp_path: Path,
) -> None:
    path = _third_unverified(tmp_path)
    recorder = Recorder()
    calls: dict[int, int] = {}

    def live(pr: int) -> dict:
        calls[pr] = calls.get(pr, 0) + 1
        # #11 is pushed to after the planner looked at it.
        head = MOVED if pr == 11 and calls[pr] > 1 else HEADS[pr]
        return passing_status(head_sha=head)

    def merge(pr, _strategy, _head, _waiver):
        recorder.merged.append(pr)
        return {"success": True, "status": "merged"}

    result = land_stack(
        path, 12, approve_gate=True,
        dependencies=recorder.deps(
            get_live_status=live, merge=merge, review_vendor=execute_plan._stack_review_refusal,
            pin_revision=lambda _pr, head: revision(head, patch_id_from_diff(
                "diff --git a/y b/y\n+changed\n")),
        ),
        claim_id="stack-3",
    )

    assert recorder.merged == [10]
    assert result["blocked"]["pr"] == 11
    assert STACK_NO_DISPATCH_ERROR in result["blocked"]["reason"]


def _run_cli(monkeypatch, capsys, argv: list[str], deps) -> tuple[int, dict]:
    monkeypatch.setattr(execute_plan, "DEFAULT_DEPENDENCIES", deps)
    monkeypatch.setattr(sys, "argv", ["execute_plan.py", *argv])
    code = execute_plan.main()
    return code, json.loads(capsys.readouterr().out)


def test_cli_exits_2_when_a_node_is_blocked(tmp_path: Path, monkeypatch, capsys) -> None:
    path = _third_unverified(tmp_path)

    code, out = _run_cli(
        monkeypatch, capsys,
        ["--execute", str(path), "--land-stack", "12", "--dry-run"],
        Recorder().deps(),
    )

    assert code == 2
    assert out["blocked"]["pr"] == 12


def test_cli_exits_0_when_the_whole_stack_lands(tmp_path: Path, monkeypatch, capsys) -> None:
    path = persisted_plan(tmp_path, stack_plan({pr: verdict(HEADS[pr]) for pr in HEADS}))
    recorder = Recorder()

    code, out = _run_cli(
        monkeypatch, capsys, ["--execute", str(path), "--land-stack", "12", "--approve-gate"], recorder.deps(),
    )

    assert code == 0
    assert out["landed"] == [10, 11, 12]


@pytest.mark.parametrize(
    "argv",
    [
        ["--land-stack", "12", "--waive-review", "hotfix"],
        ["--land-stack", "12", "--pr", "11"],
        ["--pr", "11", "--dry-run"],
        ["--land-stack", "99"],
    ],
)
def test_cli_rejects_invalid_combinations(tmp_path: Path, monkeypatch, argv: list[str]) -> None:
    path = _third_unverified(tmp_path)
    monkeypatch.setattr(execute_plan, "DEFAULT_DEPENDENCIES", Recorder().deps())
    monkeypatch.setattr(sys, "argv", ["execute_plan.py", "--execute", str(path), *argv])
    with pytest.raises(SystemExit) as excinfo:
        execute_plan.main()
    assert excinfo.value.code == 2
