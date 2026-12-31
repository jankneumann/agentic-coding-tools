"""The stack-prefix planner lands only the verified bottom of a stack.

Before this, ``--execute`` ran one node at a time and dispatched a fresh vendor
review whenever a node had no usable verdict. Landing a stack therefore either
re-reviewed everything or stopped at the first node without saying how far
the verified part reached. ``plan_stack_prefix`` answers that question
up front, from stored SHA-bound verdicts and live heads alone.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
for path in (SCRIPTS, SCRIPTS / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from stack_prefix import plan_stack_prefix, stack_order  # noqa: E402
from test_merge_plan_contract import valid_plan  # noqa: E402
from verdict_binding import PinnedRevision, bind, patch_id_from_diff  # noqa: E402

HEADS = {10: "a" * 40, 11: "b" * 40, 12: "c" * 40}
MOVED = "e" * 40
MB = "9" * 40
HUMAN = {"login": "human", "vendor": None, "session_id": None}
DIFF = (
    "diff --git a/x.txt b/x.txt\n"
    "index 0000000..1111111 100644\n"
    "--- a/x.txt\n"
    "+++ b/x.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "+new\n"
)


def clean_review() -> dict:
    return {
        "eligibility": {"eligible": True, "reason": "needs_review"},
        "dispatched": True,
        "vendors": [{"success": True, "vendor": "codex", "agent_id": "codex-local"}],
        "error": None,
        "consensus": {"summary": {"blocking_count": 0}},
    }


def revision(head_sha: str, patch_id: str | None = None) -> PinnedRevision:
    return PinnedRevision(head_sha=head_sha, merge_base_sha=MB, patch_id=patch_id)


def verdict(head_sha: str, patch_id: str | None = None) -> dict:
    return bind(clean_review(), revision=revision(head_sha, patch_id), author=HUMAN)


def stack_plan(verdicts: dict[int, dict | None]) -> dict:
    """Three reviewed implementation nodes: #10 <- #11 <- #12."""
    plan = valid_plan()
    template = plan["nodes"][0]
    nodes = []
    for index, pr in enumerate((10, 11, 12)):
        node = copy.deepcopy(template)
        node["pr"] = pr
        node["title"] = f"Stack {index + 1}"
        node["origin"] = "other"
        node["strategy"] = "rebase"
        node["definition"]["depends_on"] = [] if pr == 10 else [pr - 1]
        node["definition"]["gates"] = ["required_review"]
        node["definition"]["change_id"] = None
        if verdicts.get(pr) is not None:
            node["state"]["vendor_verdict"] = verdicts[pr]
        nodes.append(node)
    plan["nodes"] = nodes
    return plan


def live_heads(**overrides: dict) -> dict[int, dict]:
    live = {pr: {"head_sha": sha, "author": dict(HUMAN)} for pr, sha in HEADS.items()}
    for key, value in overrides.items():
        live[int(key.lstrip("pr"))].update(value)
    return live


# Scenario ID: merge-pull-requests.stack-prefix-third-unverified
def test_third_node_without_verdict_is_blocked_after_two_land() -> None:
    plan = stack_plan({10: verdict(HEADS[10]), 11: verdict(HEADS[11]), 12: None})

    result = plan_stack_prefix(plan, 12, live_heads())

    assert result["stack"] == [10, 11, 12]
    assert [entry["pr"] for entry in result["land"]] == [10, 11]
    assert result["land"][0]["basis"] == "verified verdict (current)"
    assert result["blocked"] == {
        "pr": 12,
        "reason": "no vendor review result and no review waiver recorded",
    }
    assert result["unreached"] == []


# Scenario ID: merge-pull-requests.stack-prefix-stale-blocks
def test_stale_second_node_blocks_and_third_is_unreached() -> None:
    plan = stack_plan({
        10: verdict(HEADS[10]),
        11: verdict(MOVED, "0" * 40),
        12: verdict(HEADS[12]),
    })

    result = plan_stack_prefix(
        plan, 12, live_heads(pr11={"revision": revision(HEADS[11], patch_id_from_diff(DIFF))}),
    )

    assert [entry["pr"] for entry in result["land"]] == [10]
    assert result["blocked"]["pr"] == 11
    assert result["blocked"]["reason"] == (
        f"stale verdict: reviewed {MOVED[:7]}, live {HEADS[11][:7]}"
    )
    assert result["unreached"] == [{"pr": 12, "reason": "blocked below by #11"}]


# Scenario ID: merge-pull-requests.stack-prefix-rebased-lands
def test_rebased_verdict_stays_in_the_prefix_and_revision_is_pinned_lazily() -> None:
    plan = stack_plan({
        10: verdict(HEADS[10]),
        11: verdict(MOVED, patch_id_from_diff(DIFF)),
        12: verdict(HEADS[12]),
    })
    fetched: list[int] = []

    def revision_for(pr: int) -> PinnedRevision | None:
        fetched.append(pr)
        return revision(HEADS[pr], patch_id_from_diff(DIFF))

    result = plan_stack_prefix(plan, 12, live_heads(), revision_for=revision_for)

    assert [entry["pr"] for entry in result["land"]] == [10, 11, 12]
    assert result["land"][1]["basis"] == "verified verdict (rebased)"
    assert result["blocked"] is None
    assert fetched == [11]


# Scenario ID: merge-pull-requests.live-revision-for-other-head-stale
def test_a_revision_pinned_for_another_head_never_rebases() -> None:
    pid = patch_id_from_diff(DIFF)
    plan = stack_plan({10: verdict(MOVED, pid)})

    result = plan_stack_prefix(
        plan, 10, live_heads(), revision_for=lambda _pr: revision("f" * 40, pid),
    )

    assert result["blocked"] == {
        "pr": 10, "reason": f"stale verdict: reviewed {MOVED[:7]}, live {HEADS[10][:7]}",
    }


# Scenario ID: merge-pull-requests.legacy-record-never-rebased
def test_a_legacy_verdict_on_a_moved_head_blocks_even_with_equal_patch_id() -> None:
    pid = patch_id_from_diff(DIFF)
    legacy = verdict(MOVED, pid)
    del legacy["binding"]["merge_base_sha"]
    plan = stack_plan({10: legacy})

    result = plan_stack_prefix(
        plan, 10, live_heads(), revision_for=lambda pr: revision(HEADS[pr], pid),
    )

    assert result["blocked"]["reason"].startswith("stale verdict")


def test_an_unpinnable_live_revision_blocks_a_moved_head() -> None:
    plan = stack_plan({10: verdict(MOVED, patch_id_from_diff(DIFF))})
    result = plan_stack_prefix(plan, 10, live_heads(), revision_for=lambda _pr: None)
    assert result["blocked"]["reason"].startswith("stale verdict")


def test_merged_nodes_are_skipped_and_a_lower_top_ignores_descendants() -> None:
    plan = stack_plan({11: verdict(HEADS[11]), 12: None})
    plan["nodes"][0]["state"]["outcome"] = "merged"

    result = plan_stack_prefix(plan, 11, live_heads())

    assert result["stack"] == [10, 11]
    assert result["merged"] == [10]
    assert [entry["pr"] for entry in result["land"]] == [11]


def test_cheap_path_node_lands_by_policy_without_a_verdict() -> None:
    plan = stack_plan({10: None, 11: verdict(HEADS[11])})
    plan["nodes"][0]["definition"]["kind"] = "automation"
    plan["nodes"][0]["definition"]["remediation_skill"] = "none"

    result = plan_stack_prefix(plan, 11, live_heads())

    assert result["land"][0] == {"pr": 10, "basis": "policy waiver: automation cheap path"}


@pytest.mark.parametrize(
    ("live_override", "state_override", "reason"),
    [
        ({"head_sha": "abc"}, {}, "live head sha unavailable"),
        ({"author": None}, {}, "PR author could not be determined"),
        ({}, {"outcome": "deferred"}, "node outcome is deferred"),
    ],
)
def test_first_node_fails_closed(live_override: dict, state_override: dict, reason: str) -> None:
    plan = stack_plan({10: verdict(HEADS[10]), 11: verdict(HEADS[11])})
    plan["nodes"][0]["state"].update(state_override)
    live = live_heads(pr10=live_override)

    result = plan_stack_prefix(plan, 11, live)

    assert result["land"] == []
    assert result["blocked"] == {"pr": 10, "reason": reason}
    assert [entry["pr"] for entry in result["unreached"]] == [11]


def test_self_review_by_the_live_author_blocks() -> None:
    plan = stack_plan({10: verdict(HEADS[10])})
    author = {"login": "bot", "vendor": "codex", "session_id": "codex-local"}

    result = plan_stack_prefix(plan, 10, live_heads(pr10={"author": author}))

    assert result["blocked"]["reason"].startswith("self-review: codex session codex-local")


def test_stored_operator_waiver_does_not_make_a_node_landable() -> None:
    plan = stack_plan({10: None})
    plan["nodes"][0]["state"]["review_waiver"] = {
        "reason": "hotfix", "source": "operator", "approver": "jan",
        "recorded_at": "2026-12-01T00:00:00+00:00", "eligibility_reason": None,
        "waived_head_sha": HEADS[10],
    }

    result = plan_stack_prefix(plan, 10, live_heads())

    assert result["blocked"]["pr"] == 10


def test_stack_order_is_topological_with_plan_order_tie_break() -> None:
    plan = stack_plan({})
    # Diamond: #12 depends on #10 and #11; #11 no longer depends on #10.
    plan["nodes"][1]["definition"]["depends_on"] = []
    plan["nodes"][2]["definition"]["depends_on"] = [11, 10]
    assert [node["pr"] for node in stack_order(plan, 12)] == [10, 11, 12]


def test_unknown_top_and_cycles_raise() -> None:
    plan = stack_plan({})
    with pytest.raises(ValueError, match="not in the merge plan"):
        stack_order(plan, 99)
    plan["nodes"][0]["definition"]["depends_on"] = [12]
    with pytest.raises(ValueError, match="cycle"):
        stack_order(plan, 12)
