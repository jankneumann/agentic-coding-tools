"""End-to-end arena flow for /prototype-feature (synthetic, no real agents).

Walks the data path the SKILL describes, one acceptance outcome per test
class, with every external effect injected:

  1. Hidden rubric + held-out set: prompts rendered by code never name the
     scoring phases; a sealed set is verified unseen before dispatch and
     scored only after every variant is terminal.
  2. Judge: resolved from archetype tiers in a fixture roster, family differs
     from every variant's (shared model_independence rule), recommendation
     recorded beside the human pick in prototype-findings.md; the pick
     stays human.
  3. Graft cap: at most two named parts from non-winners, enforced in
     convergence (synthesize_variants via prototype_context).
  4. Divergence: past the threshold a convergence.reframe finding reaches
     /iterate-on-plan --prototype-context.
"""

from __future__ import annotations

import json
import re
import sys
import textwrap
from pathlib import Path

import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS = REPO_ROOT / "skills"
for sub in (
    SKILLS,
    SKILLS / "parallel-infrastructure" / "scripts",
    SKILLS / "prototype-feature" / "scripts",
    SKILLS / "iterate-on-plan" / "scripts",
):
    if str(sub) not in sys.path:
        sys.path.insert(0, str(sub))

import judge  # noqa: E402
from collect_outcomes import (  # noqa: E402
    FINDINGS_FILENAME,
    build_arena_record,
    build_descriptor,
    render_findings_markdown,
    write_findings_file,
)
from dispatch_variants import plan_variants, render_variant_prompt  # noqa: E402
from held_out import (  # noqa: E402
    HeldOutCheck,
    HeldOutLeak,
    HeldOutOrderError,
    held_out_record,
    score_held_out,
    seal_check_set,
    verify_unseen,
)
from prototype_context import load_prototype_context  # noqa: E402
from shared import archetype_roster  # noqa: E402
from shared.model_independence import model_family  # noqa: E402
from variant_descriptor import GraftLimitExceeded  # noqa: E402

SCHEMA_DIR = REPO_ROOT / "openspec" / "contracts" / "prototyping" / "schemas"
CHANGE = "synthetic-arena"

ROSTER = """
    model_aliases:
      claude_code:
        premium: {model: claude-fixture-premium, thinking: high}
        standard: claude-fixture-standard
      codex:
        premium: {model: gpt-fixture-premium, thinking: high}
        standard: gpt-fixture-standard
    archetypes:
      reviewer:
        write_capable: true
        model: premium
      implementer:
        write_capable: true
        model: standard
"""

SCORING_TERMS = re.compile(r"validate-feature|--phase|\bsmoke\b|\bscor(e|es|ed|ing)\b|held[- ]?out|judge", re.I)


@pytest.fixture()
def roster(tmp_path: Path):
    path = tmp_path / "archetypes.yaml"
    path.write_text(textwrap.dedent(ROSTER).lstrip())
    archetype_roster.clear_archetypes_raw_cache()
    yield path
    archetype_roster.clear_archetypes_raw_cache()


@pytest.fixture(scope="module")
def arena_schema() -> dict:
    return json.loads((SCHEMA_DIR / "arena-record.schema.json").read_text())


def _run_variants(tmp_path: Path):
    """Plan, render prompts, seal + verify, 'run' variants, score held-out."""
    plan = plan_variants(change_id=CHANGE)
    worktrees = {s.variant_id: tmp_path / s.worktree_relpath for s in plan.variants}
    for wt in worktrees.values():
        wt.mkdir(parents=True)
    prompts = {
        s.variant_id: render_variant_prompt(s, CHANGE, f"Favour the {s.angle} design.")
        for s in plan.variants
    }
    checks = [
        HeldOutCheck(id="ho-boot", description="service answers on its health route",
                     command=("python", "-c", "boot")),
        HeldOutCheck(id="ho-roundtrip", description="record survives a save and reload",
                     command=("python", "-c", "roundtrip")),
    ]
    sealed = seal_check_set(checks, tmp_path / "common" / "prototype-holdout" / CHANGE)
    verify_unseen(sealed, prompts, list(worktrees.values()))
    return plan, worktrees, prompts, sealed


class TestOutcome1HiddenRubricAndHeldOut:
    def test_prompts_hide_rubric_and_held_out_scored_after(self, tmp_path: Path) -> None:
        plan, worktrees, prompts, sealed = _run_variants(tmp_path)
        for text in prompts.values():
            assert not SCORING_TERMS.search(text), text
            assert "ho-boot" not in text and str(sealed.holdout_dir) not in text

        status = {s.variant_id: "running" for s in plan.variants}
        with pytest.raises(HeldOutOrderError):
            score_held_out(sealed, status, worktrees, runner=lambda argv, cwd: 0)

        status = {"v1": "finished", "v2": "finished", "v3": "failed"}
        ran: list[tuple[str, str]] = []

        def runner(argv, cwd):
            ran.append((cwd.name, argv[-1]))
            return 1 if (cwd.name, argv[-1]) == ("v2", "roundtrip") else 0

        scored = score_held_out(sealed, status, worktrees, runner=runner)
        assert all(cwd != "v3" for cwd, _ in ran)
        assert scored["results"]["v1"] == {"passed": 2, "total": 2, "failed": []}
        assert scored["results"]["v2"] == {"passed": 1, "total": 2, "failed": ["ho-roundtrip"]}
        assert scored["results"]["v3"]["passed"] == 0

    def test_leaked_check_blocks_dispatch(self, tmp_path: Path) -> None:
        plan, worktrees, prompts, sealed = _run_variants(tmp_path)
        prompts["v1"] += "\nAlso make sure ho-boot passes."
        with pytest.raises(HeldOutLeak):
            verify_unseen(sealed, prompts, list(worktrees.values()))


def _descriptors(held: dict | None = None, roster: Path | None = None):
    picks = {
        "v1": {"data_model": True, "api": False, "tests": True, "layout": True},
        "v2": {"data_model": False, "api": True, "tests": False, "layout": False},
        "v3": {"data_model": False, "api": False, "tests": False, "layout": False},
    }
    out = []
    for vid in ("v1", "v2", "v3"):
        model = judge.variant_identity("claude_code", archetypes_path=roster)["model"] if roster else None
        out.append(build_descriptor(
            variant_id=vid, angle=f"angle-{vid}", vendor="claude_code", change_id=CHANGE,
            scoring={"smoke": {"pass": True}, "spec": {"covered": 2, "total": 2, "missing": []}},
            human_picks=picks[vid], vendor_fallback=True, model=model,
            held_out=(held or {}).get(vid),
        ))
    return out


class TestOutcome2JudgeBesideHumanPick:
    def test_cross_family_judge_recorded_but_human_decides(
        self, tmp_path: Path, roster: Path, arena_schema: dict
    ) -> None:
        plan, worktrees, _prompts, sealed = _run_variants(tmp_path)
        scored = score_held_out(sealed, {v: "finished" for v in worktrees}, worktrees,
                                runner=lambda argv, cwd: 0)
        descriptors = _descriptors(scored["results"], roster)
        identities = [judge.variant_identity("claude_code", archetypes_path=roster)] * 3

        selection = judge.select_judge(identities, available=["claude_code", "codex"],
                                       archetypes_path=roster)
        assert selection["status"] == "selected"
        variant_families = {model_family(**i) for i in identities}
        assert selection["family"] not in variant_families
        assert selection["model"] == "gpt-fixture-premium"  # reviewer tier from the roster

        verdict = judge.parse_judge_verdict(
            json.dumps({"recommendation": "v2", "rationale": "smaller surface"}), ["v1", "v2", "v3"]
        )
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [{"variant_id": "v2", "part": "api"}],
                        "picked_by": "human"},
            changed_paths_by_variant={"v1": ["a.py"], "v2": ["a.py"], "v3": ["a.py"]},
            held_out=held_out_record(sealed, scored),
            judge=judge.judge_record(selection, verdict),
        )
        jsonschema.validate(arena, arena_schema)
        out = write_findings_file(change_dir=tmp_path / CHANGE, descriptors=descriptors, arena=arena)
        body = out.read_text()
        assert "| Human pick (decides) | Judge recommendation (advisory) |" in body
        assert "| v1 (grafts: v2:api) | v2: smaller surface" in body

        ctx = load_prototype_context(change_dir=tmp_path / CHANGE)
        assert ctx.synthesis_plan["winner"] == "v1"
        assert ctx.arena["judge"]["recommendation"] == "v2"

    def test_same_family_only_leaves_judge_unavailable(self, roster: Path) -> None:
        identities = [judge.variant_identity("claude_code", archetypes_path=roster)] * 3
        selection = judge.select_judge(identities, available=["claude_code"], archetypes_path=roster)
        assert selection["status"] == "unavailable"
        assert judge.judge_record(selection, None)["status"] == "unavailable"


class TestOutcome3GraftCapInConvergence:
    def test_cap_enforced_when_writing_and_when_converging(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        three = [{"variant_id": "v2", "part": "retry policy"},
                 {"variant_id": "v3", "part": "error mapping"}]
        # v2's api aspect pick already counts as one graft -> 3 total.
        with pytest.raises(GraftLimitExceeded):
            build_arena_record(descriptors=descriptors,
                               human_pick={"winner": "v1", "grafts": three, "picked_by": "human"},
                               changed_paths_by_variant={})
        # A hand-edited file that bypasses the writer still fails in convergence.
        arena = build_arena_record(descriptors=descriptors,
                                   human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
                                   changed_paths_by_variant={})
        arena["human_pick"]["grafts"] = three
        change_dir = tmp_path / CHANGE
        change_dir.mkdir()
        (change_dir / FINDINGS_FILENAME).write_text(
            render_findings_markdown(change_id=CHANGE, descriptors=descriptors, arena=arena)
        )
        with pytest.raises(GraftLimitExceeded):
            load_prototype_context(change_dir=change_dir)


class TestOutcome4DivergenceReframe:
    def test_reframe_consumed_by_iterate_on_plan(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant={"v1": ["svc/a.py", "x.py"], "v2": ["lib/b.py"], "v3": ["cli/c.py"]},
            divergence_threshold=0.7,
        )
        write_findings_file(change_dir=tmp_path / CHANGE, descriptors=descriptors, arena=arena)
        ctx = load_prototype_context(change_dir=tmp_path / CHANGE)
        reframe = [f for f in ctx.synthesis_plan["recommended_findings"]
                   if f["type"] == "convergence.reframe"]
        assert len(reframe) == 1
        assert reframe[0]["criticality"] == "high"
        assert reframe[0]["source_variants"] == ["v1", "v2", "v3"]
        jsonschema.validate(
            ctx.synthesis_plan,
            json.loads((SCHEMA_DIR / "synthesis-plan.schema.json").read_text()),
        )
