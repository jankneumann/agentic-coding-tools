"""--prototype-context consumes the arena record (synthetic data only).

Spec scenarios (skill-workflow, apply-arena-discipline-to-prototype-feature):
- DivergenceReframe.reframe-finding-consumed-by-iterate-on-plan
- GraftCap.graft-cap-enforced-in-convergence
- LegacyFindings.legacy-findings-load-with-arena-unrecorded
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest

_SKILLS = Path(__file__).resolve().parents[2]
for p in (
    _SKILLS / "parallel-infrastructure" / "scripts",
    _SKILLS / "prototype-feature" / "scripts",
    _SKILLS / "iterate-on-plan" / "scripts",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from collect_outcomes import (  # noqa: E402
    FINDINGS_FILENAME,
    build_arena_record,
    build_descriptor,
    render_findings_markdown,
    write_findings_file,
)
from prototype_context import (  # noqa: E402
    ARENA_UNRECORDED_FINDING,
    PrototypeContextMissing,
    load_prototype_context,
)
from variant_descriptor import GraftLimitExceeded, synthesize_variants  # noqa: E402

SCHEMA = Path(__file__).resolve().parents[3] / "openspec" / "contracts" / "prototyping" / "schemas"
NO_PICKS = {"data_model": False, "api": False, "tests": False, "layout": False}


def _d(vid: str, **picks: bool):
    return build_descriptor(
        variant_id=vid,
        angle=f"angle-{vid}",
        vendor="synthetic-vendor",
        change_id="synthetic-change",
        scoring={"smoke": {"pass": True}, "spec": {"covered": 1, "total": 1, "missing": []}},
        human_picks={**NO_PICKS, **picks},
    )


def _descriptors():
    return [_d("v1", data_model=True, layout=True), _d("v2", api=True), _d("v3", tests=True)]


DIVERGENT = {"v1": ["a.py"], "v2": ["b.py"], "v3": ["c.py"]}
CONVERGENT = {"v1": ["a.py", "b.py"], "v2": ["a.py", "b.py"], "v3": ["a.py", "b.py"]}


def _types(ctx) -> list[str]:
    return [f["type"] for f in ctx.synthesis_plan["recommended_findings"]]


@pytest.fixture(scope="module")
def plan_schema() -> dict:
    return json.loads((SCHEMA / "synthesis-plan.schema.json").read_text())


class TestArenaConsumed:
    def test_reframe_reaches_recommended_findings(self, tmp_path: Path, plan_schema: dict) -> None:
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=DIVERGENT,
        )
        write_findings_file(change_dir=tmp_path / "c", descriptors=descriptors, arena=arena)
        ctx = load_prototype_context(change_dir=tmp_path / "c")
        assert ctx.arena == arena
        assert "convergence.reframe" in _types(ctx)
        reframe = next(f for f in ctx.synthesis_plan["recommended_findings"]
                       if f["type"] == "convergence.reframe")
        assert reframe["criticality"] == "high"
        assert ctx.synthesis_plan["divergence"]["reframe"] is True
        assert ctx.synthesis_plan["winner"] == "v1"
        assert "convergence.arena-unrecorded" not in _types(ctx)
        jsonschema.validate(ctx.synthesis_plan, plan_schema)

    def test_no_reframe_below_threshold(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=CONVERGENT,
        )
        write_findings_file(change_dir=tmp_path / "c", descriptors=descriptors, arena=arena)
        ctx = load_prototype_context(change_dir=tmp_path / "c")
        assert "convergence.reframe" not in _types(ctx)
        assert ctx.synthesis_plan["divergence"]["score"] == 0

    def test_arena_block_never_parsed_as_descriptor(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=CONVERGENT,
        )
        write_findings_file(change_dir=tmp_path / "c", descriptors=descriptors, arena=arena)
        ctx = load_prototype_context(change_dir=tmp_path / "c")
        assert [d.variant_id for d in ctx.descriptors] == ["v1", "v2", "v3"]

    def test_named_graft_emits_graft_finding(self, tmp_path: Path) -> None:
        descriptors = [_d("v1", data_model=True, api=True, tests=True, layout=True), _d("v2")]
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [{"variant_id": "v2", "part": "Retry Policy"}],
                        "picked_by": "human"},
            changed_paths_by_variant=CONVERGENT,
        )
        write_findings_file(change_dir=tmp_path / "c", descriptors=descriptors, arena=arena)
        ctx = load_prototype_context(change_dir=tmp_path / "c")
        assert "convergence.graft-v2-retry-policy" in _types(ctx)

    def test_hand_edited_excess_grafts_fail_closed(self, tmp_path: Path) -> None:
        # The convergence step itself enforces the cap: a findings file edited
        # after it was written cannot smuggle a third graft past it.
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=CONVERGENT,
        )
        arena["human_pick"]["grafts"] = [{"variant_id": "v2", "part": p} for p in ("x", "y", "z")]
        change_dir = tmp_path / "c"
        change_dir.mkdir()
        (change_dir / FINDINGS_FILENAME).write_text(
            render_findings_markdown(change_id="c", descriptors=descriptors, arena=arena)
        )
        with pytest.raises(GraftLimitExceeded):
            load_prototype_context(change_dir=change_dir)

    def test_two_arena_blocks_refused(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        arena = build_arena_record(
            descriptors=descriptors,
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=CONVERGENT,
        )
        body = render_findings_markdown(change_id="c", descriptors=descriptors, arena=arena)
        change_dir = tmp_path / "c"
        change_dir.mkdir()
        (change_dir / FINDINGS_FILENAME).write_text(body + "\n```json\n" + json.dumps(arena) + "\n```\n")
        with pytest.raises(PrototypeContextMissing, match="arena records"):
            load_prototype_context(change_dir=change_dir)


class TestLegacyFindings:
    def test_legacy_file_loads_and_flags_missing_arena(self, tmp_path: Path) -> None:
        descriptors = _descriptors()
        write_findings_file(change_dir=tmp_path / "c", descriptors=descriptors)
        ctx = load_prototype_context(change_dir=tmp_path / "c")
        assert ctx.arena is None
        expected = synthesize_variants(descriptors, change_id="c")
        assert ctx.synthesis_plan["recommended_findings"][:-1] == expected["recommended_findings"]
        assert ctx.synthesis_plan["recommended_findings"][-1] == ARENA_UNRECORDED_FINDING
        assert ARENA_UNRECORDED_FINDING["criticality"] == "low"
        assert "winner" not in ctx.synthesis_plan
        assert ctx.synthesis_plan["per_aspect_picks"] == expected["per_aspect_picks"]
