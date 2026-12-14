"""Arena disciplines in the convergence step (synthesize_variants).

Spec: skill-workflow "Graft Cap Enforced in Prototype Convergence" and
"Divergence Reframe Finding". Fixtures are synthetic; no model ids.
"""

from __future__ import annotations

import jsonschema
import pytest
from variant_descriptor import (
    MAX_GRAFTS,
    AutomatedScores,
    GraftLimitExceeded,
    VariantDescriptor,
    check_graft_cap,
    count_grafts,
    divergence_score,
    synthesize_variants,
)

NO_PICKS = {"data_model": False, "api": False, "tests": False, "layout": False}


def _vd(vid: str, **picks: bool) -> VariantDescriptor:
    return VariantDescriptor(
        variant_id=vid,
        angle="simplest",
        vendor="claude_code",
        branch=f"prototype/add-foo/{vid}",
        automated_scores=AutomatedScores(smoke_pass=True, spec_covered=1, spec_total=1),
        human_picks={**NO_PICKS, **picks},
    )


def _arena(winner: str, grafts=None, changed_paths=None, threshold=0.7) -> dict:
    arena = {
        "record": "arena",
        "human_pick": {"winner": winner, "grafts": grafts or [], "picked_by": "human"},
    }
    if changed_paths is not None:
        arena["divergence"] = {
            "metric": "mean-pairwise-jaccard",
            "threshold": threshold,
            "score": None,
            "changed_paths": changed_paths,
        }
    return arena


class TestCountGrafts:
    def test_winner_picks_are_not_grafts(self) -> None:
        ds = [_vd("v1", data_model=True, api=True), _vd("v2")]
        assert count_grafts(ds, "v1") == []

    def test_non_winner_aspect_pick_is_a_graft(self) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2", tests=True)]
        assert count_grafts(ds, "v1") == [{"variant_id": "v2", "part": "tests"}]

    def test_named_aspect_part_dedupes_with_aspect_pick(self) -> None:
        ds = [_vd("v1"), _vd("v2", tests=True)]
        grafts = count_grafts(ds, "v1", [{"variant_id": "v2", "part": "Tests"}])
        assert grafts == [{"variant_id": "v2", "part": "tests"}]

    def test_dashed_aspect_spelling_dedupes(self) -> None:
        ds = [_vd("v1"), _vd("v2", data_model=True)]
        grafts = count_grafts(ds, "v1", [{"variant_id": "v2", "part": "data-model"}])
        assert len(grafts) == 1

    def test_graft_from_winner_is_refused(self) -> None:
        ds = [_vd("v1"), _vd("v2")]
        with pytest.raises(ValueError, match="winner"):
            count_grafts(ds, "v1", [{"variant_id": "v1", "part": "retry-helper"}])

    def test_unknown_variant_is_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown variant"):
            count_grafts([_vd("v1"), _vd("v2")], "v1", [{"variant_id": "v9", "part": "x"}])

    def test_unknown_winner_is_refused(self) -> None:
        with pytest.raises(ValueError, match="winner"):
            count_grafts([_vd("v1"), _vd("v2")], "v7")

    def test_blank_part_is_refused(self) -> None:
        with pytest.raises(ValueError, match="non-blank"):
            count_grafts([_vd("v1"), _vd("v2")], "v1", [{"variant_id": "v2", "part": "  "}])


class TestGraftCap:
    def test_cap_is_two(self) -> None:
        assert MAX_GRAFTS == 2

    def test_two_grafts_converge(self, synthesis_plan_schema: dict) -> None:
        ds = [_vd("v1", data_model=True, api=True, layout=True), _vd("v2", tests=True), _vd("v3")]
        plan = synthesize_variants(
            ds, "add-foo", arena=_arena("v1", [{"variant_id": "v3", "part": "retry-helper"}])
        )
        jsonschema.validate(plan, synthesis_plan_schema)
        assert plan["winner"] == "v1"
        assert plan["grafts"] == [
            {"variant_id": "v2", "part": "tests"},
            {"variant_id": "v3", "part": "retry-helper"},
        ]
        assert plan["per_aspect_picks"]["tests"]["source"] == "v2"
        types = [f["type"] for f in plan["recommended_findings"]]
        assert "convergence.graft-v3-retry-helper" in types

    def test_third_graft_fails_closed_in_convergence(self) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2", tests=True, api=True), _vd("v3")]
        arena = _arena("v1", [{"variant_id": "v3", "part": "retry-helper"}])
        with pytest.raises(GraftLimitExceeded, match="at most 2"):
            synthesize_variants(ds, "add-foo", arena=arena)

    def test_hand_edited_grafts_still_rechecked(self) -> None:
        # The record claims two grafts, but the descriptors' aspect picks add more.
        ds = [_vd("v1"), _vd("v2", tests=True, api=True, layout=True)]
        with pytest.raises(GraftLimitExceeded):
            synthesize_variants(ds, "add-foo", arena=_arena("v1"))

    def test_check_graft_cap_returns_grafts_under_limit(self) -> None:
        ds = [_vd("v1"), _vd("v2", tests=True)]
        assert check_graft_cap(ds, "v1") == [{"variant_id": "v2", "part": "tests"}]

    def test_winner_is_source_when_picked(self) -> None:
        ds = [_vd("v1", api=False), _vd("v2", api=True), _vd("v3", api=True)]
        plan = synthesize_variants(ds, "add-foo", arena=_arena("v3", []))
        assert plan["per_aspect_picks"]["api"]["source"] == "v3"

    def test_non_human_pick_is_refused(self) -> None:
        arena = _arena("v1")
        arena["human_pick"]["picked_by"] = "judge"
        with pytest.raises(ValueError, match="human"):
            synthesize_variants([_vd("v1"), _vd("v2")], "add-foo", arena=arena)

    def test_no_arena_is_unchanged(self) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2", tests=True, api=True, layout=True)]
        plan = synthesize_variants(ds, "add-foo")
        assert "winner" not in plan and "grafts" not in plan and "divergence" not in plan


class TestDivergence:
    def test_disjoint_sets_score_one(self) -> None:
        assert divergence_score({"v1": ["a"], "v2": ["b"], "v3": ["c"]}) == 1.0

    def test_identical_sets_score_zero(self) -> None:
        assert divergence_score({"v1": ["a", "b"], "v2": ["b", "a"]}) == 0.0

    def test_partial_overlap(self) -> None:
        # |a∩b| = 1, |a∪b| = 3 → distance 2/3
        assert divergence_score({"v1": ["a", "b"], "v2": ["b", "c"]}) == 0.6667

    def test_fewer_than_two_usable_variants_is_none(self) -> None:
        assert divergence_score({"v1": ["a"], "v2": []}) is None
        assert divergence_score({}) is None

    def test_reframe_emitted_past_threshold(self, synthesis_plan_schema: dict) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2"), _vd("v3")]
        paths = {"v1": ["src/a.py"], "v2": ["lib/b.py"], "v3": ["pkg/c.py"]}
        plan = synthesize_variants(ds, "add-foo", arena=_arena("v1", changed_paths=paths))
        jsonschema.validate(plan, synthesis_plan_schema)
        reframes = [f for f in plan["recommended_findings"] if f["type"] == "convergence.reframe"]
        assert len(reframes) == 1
        assert reframes[0]["criticality"] == "high"
        assert reframes[0]["source_variants"] == ["v1", "v2", "v3"]
        assert "1.0" in reframes[0]["description"] and "0.7" in reframes[0]["description"]
        assert plan["divergence"] == {"score": 1.0, "threshold": 0.7, "reframe": True}

    def test_no_reframe_at_or_below_threshold(self) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2")]
        paths = {"v1": ["a", "b", "c"], "v2": ["a", "b", "c", "d"]}
        plan = synthesize_variants(ds, "add-foo", arena=_arena("v1", changed_paths=paths))
        assert not [f for f in plan["recommended_findings"] if f["type"] == "convergence.reframe"]
        assert plan["divergence"]["reframe"] is False

    def test_score_recomputed_from_paths(self) -> None:
        ds = [_vd("v1", data_model=True), _vd("v2")]
        arena = _arena("v1", changed_paths={"v1": ["a"], "v2": ["b"]})
        arena["divergence"]["score"] = 0.01  # stale / hand-edited
        plan = synthesize_variants(ds, "add-foo", arena=arena)
        assert plan["divergence"]["score"] == 1.0
        assert plan["divergence"]["reframe"] is True

    def test_threshold_out_of_range_is_refused(self) -> None:
        ds = [_vd("v1"), _vd("v2")]
        with pytest.raises(ValueError, match=r"\[0, 1\]"):
            synthesize_variants(
                ds, "add-foo", arena=_arena("v1", changed_paths={"v1": ["a"]}, threshold=1.5)
            )


class TestOptionalDescriptorFields:
    def test_model_and_held_out_round_trip(self, variant_descriptor_schema: dict) -> None:
        d = _vd("v1")
        d.model = "synthetic-model-a"
        d.automated_scores.held_out = {"passed": 1, "total": 2, "failed": ["h2"]}
        payload = d.to_dict()
        jsonschema.validate(payload, variant_descriptor_schema)
        again = VariantDescriptor.from_dict(payload)
        assert again.model == "synthetic-model-a"
        assert again.automated_scores.held_out == {"passed": 1, "total": 2, "failed": ["h2"]}

    def test_legacy_payload_omits_new_fields(self) -> None:
        payload = _vd("v1").to_dict()
        assert "model" not in payload
        assert "held_out" not in payload["automated_scores"]
