"""A PR that is pushed to on every read cannot launder a review.

The fake PR below advances its head on every ``get_live_status`` and every
``pin_revision`` call: the worst schedule a racing pusher could produce. Some
heads share content (a rebase), most do not. Across the fresh, reuse, and
stack-prefix paths, two properties must hold:

* every stored binding equals ``pin_revision(binding.head_sha)`` recomputed:
  its patch-id describes exactly the head it names;
* nothing merges unless the merged head's content equals the bound content.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
TESTS = Path(__file__).resolve().parent
for path in (SCRIPTS, SCRIPTS / "tests", TESTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import execute_plan  # noqa: E402
from execute_plan import execute_node, land_stack  # noqa: E402
from plan_storage import FilePlanStore  # noqa: E402
from test_execute_plan import (  # noqa: E402
    HUMAN,
    _gated_implementation_plan,
    clean_review,
    dependencies,
    passing_status,
    persisted_plan,
)
from test_stack_prefix import stack_plan  # noqa: E402
from verdict_binding import PinnedRevision, bind  # noqa: E402

MB = "9" * 40
CONTENTS = ("1" * 40, "2" * 40)


class RacingPR:
    """PR heads that advance on every read; content repeats so rebases occur."""

    def __init__(self, seed: int, prs: tuple[int, ...]) -> None:
        self.rng = random.Random(seed)
        self.index = dict.fromkeys(prs, 0)
        self.content: dict[str, str] = {}
        self.merges: list[tuple[int, str]] = []
        for pr in prs:
            self._mint(pr)

    def head(self, pr: int) -> str:
        return f"{pr:04d}{self.index[pr]:036x}"

    def _mint(self, pr: int) -> None:
        self.content[self.head(pr)] = self.rng.choice(CONTENTS)

    def advance(self, pr: int) -> None:
        self.index[pr] += 1
        self._mint(pr)

    def live(self, pr: int) -> dict:
        self.advance(pr)
        return passing_status(head_sha=self.head(pr))

    def pin(self, pr: int, head_sha: str) -> PinnedRevision | None:
        self.advance(pr)
        if head_sha not in self.content:
            return None
        return PinnedRevision(head_sha, MB, self.content[head_sha])

    def merge(self, pr, _strategy, head, _waiver) -> dict:
        self.merges.append((pr, head))
        return {"success": True, "status": "merged"}

    def review(self, _pr, _origin, _comments, _author, revision) -> dict:
        review = clean_review()
        review["reviewed_head_sha"] = revision.head_sha
        review["head_moved"] = False
        return review

    def stored_verdict(self, pr: int) -> dict:
        head = self.head(pr)
        return bind(clean_review(), revision=PinnedRevision(head, MB, self.content[head]),
                    author=HUMAN)

    def deps(self, **overrides):
        values = {
            "get_live_status": self.live,
            "pin_revision": self.pin,
            "merge": self.merge,
            "review_vendor": self.review,
        }
        values.update(overrides)
        return dependencies(**values)


def _assert_properties(racing: RacingPR, plan_path: Path) -> None:
    nodes = {node["pr"]: node for node in FilePlanStore(plan_path).load()["nodes"]}
    for node in nodes.values():
        verdict = node["state"].get("vendor_verdict")
        binding = verdict.get("binding") if isinstance(verdict, dict) else None
        if not binding or binding.get("merge_base_sha") is None:
            continue
        recomputed = racing.pin(node["pr"], binding["head_sha"])
        assert recomputed is not None
        assert (binding["head_sha"], binding["merge_base_sha"], binding["patch_id"]) == (
            recomputed.head_sha, recomputed.merge_base_sha, recomputed.patch_id,
        )
    for pr, head in racing.merges:
        binding = nodes[pr]["state"]["vendor_verdict"]["binding"]
        assert racing.content[head] == binding["patch_id"], (pr, head, binding)


SEEDS = range(40)


@pytest.mark.parametrize("seed", SEEDS)
def test_fresh_path_under_a_racing_pusher(tmp_path: Path, seed: int) -> None:
    racing = RacingPR(seed, (11,))
    path = persisted_plan(tmp_path, _gated_implementation_plan())
    execute_node(path, 11, approve_gate=True, dependencies=racing.deps())
    _assert_properties(racing, path)


@pytest.mark.parametrize("seed", SEEDS)
def test_reuse_path_under_a_racing_pusher(tmp_path: Path, seed: int) -> None:
    racing = RacingPR(seed, (11,))
    path = persisted_plan(tmp_path, _gated_implementation_plan(racing.stored_verdict(11)))
    execute_node(
        path, 11, approve_gate=True,
        dependencies=racing.deps(review_vendor=execute_plan._stack_review_refusal),
    )
    _assert_properties(racing, path)


@pytest.mark.parametrize("seed", SEEDS)
def test_stack_prefix_under_a_racing_pusher(tmp_path: Path, seed: int) -> None:
    racing = RacingPR(seed, (10, 11, 12))
    plan = stack_plan({pr: racing.stored_verdict(pr) for pr in (10, 11, 12)})
    path = persisted_plan(tmp_path, plan)
    land_stack(path, 12, approve_gate=True, dependencies=racing.deps(
        review_vendor=execute_plan._stack_review_refusal,
    ), claim_id=f"race-{seed}")
    _assert_properties(racing, path)


def test_the_race_is_not_vacuous(tmp_path: Path) -> None:
    """Some runs merge on a rebased verdict and some refuse a stale one."""
    rebased_merges = refusals = 0
    for seed in SEEDS:
        racing = RacingPR(seed, (11,))
        path = persisted_plan(tmp_path / str(seed),
                              _gated_implementation_plan(racing.stored_verdict(11)))
        bound = racing.head(11)
        execute_node(path, 11, approve_gate=True,
                     dependencies=racing.deps(review_vendor=execute_plan._stack_review_refusal))
        if any(head != bound for _pr, head in racing.merges):
            rebased_merges += 1
        elif not racing.merges:
            refusals += 1
    assert rebased_merges > 0
    assert refusals > 0
