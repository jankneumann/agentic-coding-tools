"""Arena record assembly and the Selection section of prototype-findings.md.

Spec scenarios (skill-workflow, apply-arena-discipline-to-prototype-feature):
- ArenaJudge.judge-recommendation-recorded-beside-human-pick
- ArenaJudge.pick-stays-human
- GraftCap.graft-cap-enforced-before-write
- DivergenceReframe.divergence-recorded

All data is synthetic.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest

_TESTS = Path(__file__).resolve().parents[2]
for p in (_TESTS / "parallel-infrastructure" / "scripts", _TESTS / "prototype-feature" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from collect_outcomes import (  # noqa: E402
    FINDINGS_FILENAME,
    build_arena_record,
    build_descriptor,
    changed_paths,
    render_findings_markdown,
    write_findings_file,
)
from variant_descriptor import GraftLimitExceeded  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "openspec" / "contracts" / "prototyping" / "schemas"
NO_PICKS = {"data_model": False, "api": False, "tests": False, "layout": False}


@pytest.fixture(scope="module")
def arena_schema() -> dict:
    return json.loads((SCHEMA_DIR / "arena-record.schema.json").read_text())


@pytest.fixture(scope="module")
def descriptor_schema() -> dict:
    return json.loads((SCHEMA_DIR / "variant-descriptor.schema.json").read_text())


def _scoring() -> dict:
    return {"smoke": {"pass": True}, "spec": {"covered": 3, "total": 3, "missing": []}}


def _descriptor(vid: str, picks: dict | None = None, **kw):
    return build_descriptor(
        variant_id=vid,
        angle=f"angle-{vid}",
        vendor="synthetic-vendor-a",
        change_id="synthetic-change",
        scoring=_scoring(),
        human_picks=picks or dict(NO_PICKS),
        **kw,
    )


def _descriptors():
    return [_descriptor("v1"), _descriptor("v2"), _descriptor("v3")]


RECORDED_JUDGE = {
    "status": "recorded",
    "vendor": "synthetic-vendor-b",
    "model": "synthetic-model-b",
    "tier": "premium",
    "family": "family-b",
    "independence": {"status": "independent"},
    "recommendation": "v2",
    "rationale": "cleaner API seam",
    "reason": None,
}

PATHS = {"v1": ["a.py", "b.py"], "v2": ["b.py", "c.py"], "v3": ["a.py", "b.py"]}


class TestBuildArenaRecord:
    def test_record_validates_against_schema(self, arena_schema: dict) -> None:
        record = build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [{"variant_id": "v2", "part": "api"}],
                        "picked_by": "human"},
            changed_paths_by_variant=PATHS,
            judge=RECORDED_JUDGE,
        )
        jsonschema.validate(record, arena_schema)
        assert record["rubric"] == {"visibility": "hidden"}
        assert record["held_out"] is None

    def test_human_pick_wins_over_judge_recommendation(self) -> None:
        record = build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=PATHS,
            judge=RECORDED_JUDGE,
        )
        assert record["human_pick"]["winner"] == "v1"
        assert record["judge"]["recommendation"] == "v2"

    @pytest.mark.parametrize("picked_by", ["judge", None, "model"])
    def test_non_human_pick_refused(self, picked_by) -> None:
        with pytest.raises(ValueError, match="human"):
            build_arena_record(
                descriptors=_descriptors(),
                human_pick={"winner": "v2", "grafts": [], "picked_by": picked_by},
                changed_paths_by_variant=PATHS,
                judge=RECORDED_JUDGE,
            )

    def test_judge_defaults_to_disabled(self) -> None:
        record = build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=PATHS,
        )
        assert record["judge"] == {"status": "disabled"}

    def test_three_named_grafts_refused(self) -> None:
        with pytest.raises(GraftLimitExceeded):
            build_arena_record(
                descriptors=_descriptors(),
                human_pick={
                    "winner": "v1",
                    "grafts": [
                        {"variant_id": "v2", "part": "api"},
                        {"variant_id": "v2", "part": "retry policy"},
                        {"variant_id": "v3", "part": "tests"},
                    ],
                    "picked_by": "human",
                },
                changed_paths_by_variant=PATHS,
            )

    def test_aspect_picks_on_non_winners_count_toward_the_cap(self) -> None:
        descriptors = [
            _descriptor("v1"),
            _descriptor("v2", {**NO_PICKS, "api": True, "tests": True}),
            _descriptor("v3"),
        ]
        with pytest.raises(GraftLimitExceeded):
            build_arena_record(
                descriptors=descriptors,
                human_pick={"winner": "v1", "grafts": [{"variant_id": "v3", "part": "layout"}],
                            "picked_by": "human"},
                changed_paths_by_variant=PATHS,
            )

    def test_divergence_recorded_with_threshold(self) -> None:
        record = build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=PATHS,
            divergence_threshold=0.2,
        )
        div = record["divergence"]
        assert div["metric"] == "mean-pairwise-jaccard"
        assert div["threshold"] == 0.2
        # v1/v3 identical (0), v1/v2 and v2/v3 share 1 of 3 (2/3 each).
        assert div["score"] == pytest.approx(round((0 + 2 / 3 + 2 / 3) / 3, 4))

    @pytest.mark.parametrize("bad", [-0.1, 1.5, "0.7", True])
    def test_bad_threshold_refused(self, bad) -> None:
        with pytest.raises(ValueError, match="threshold"):
            build_arena_record(
                descriptors=_descriptors(),
                human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
                changed_paths_by_variant=PATHS,
                divergence_threshold=bad,
            )


class TestSelectionSection:
    def _arena(self, **kw):
        return build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [{"variant_id": "v2", "part": "api"}],
                        "picked_by": "human"},
            changed_paths_by_variant=PATHS,
            **kw,
        )

    def test_both_columns_present(self) -> None:
        body = render_findings_markdown(
            change_id="synthetic-change", descriptors=_descriptors(),
            arena=self._arena(judge=RECORDED_JUDGE),
        )
        assert "## Selection" in body
        assert "| Human pick (decides) | Judge recommendation (advisory) |" in body
        row = next(line for line in body.splitlines() if line.startswith("| v1 (grafts"))
        assert "v2:api" in row
        assert "v2: cleaner API seam" in row

    def test_disabled_judge_cell(self) -> None:
        body = render_findings_markdown(
            change_id="synthetic-change", descriptors=_descriptors(), arena=self._arena()
        )
        assert "(judge not enabled)" in body

    def test_reframe_note_above_threshold(self) -> None:
        body = render_findings_markdown(
            change_id="synthetic-change", descriptors=_descriptors(),
            arena=self._arena(divergence_threshold=0.1),
        )
        assert "reframe recommended" in body

    def test_held_out_line(self) -> None:
        held = {
            "sha256": "0" * 64, "sealed_at": "t0", "scored_at": "t1", "check_ids": ["h1"],
            "results": {"v1": {"passed": 1, "total": 1, "failed": []},
                        "v2": {"passed": 0, "total": 1, "failed": ["h1"]},
                        "v3": {"passed": 1, "total": 1, "failed": []}},
        }
        body = render_findings_markdown(
            change_id="synthetic-change", descriptors=_descriptors(),
            arena=self._arena(held_out=held),
        )
        assert "scored after all variants finished" in body
        assert "v2 0/1" in body

    def test_arena_json_block_round_trips(self, arena_schema: dict) -> None:
        arena = self._arena(judge=RECORDED_JUDGE)
        body = render_findings_markdown(
            change_id="synthetic-change", descriptors=_descriptors(), arena=arena
        )
        selection = body.split("## Selection", 1)[1]
        block = selection.split("```json\n", 1)[1].split("\n```", 1)[0]
        parsed = json.loads(block)
        jsonschema.validate(parsed, arena_schema)
        assert parsed == arena


class TestWriteFindingsFile:
    def test_writes_arena_section(self, tmp_path: Path) -> None:
        arena = build_arena_record(
            descriptors=_descriptors(),
            human_pick={"winner": "v1", "grafts": [], "picked_by": "human"},
            changed_paths_by_variant=PATHS,
        )
        out = write_findings_file(change_dir=tmp_path / "c", descriptors=_descriptors(), arena=arena)
        assert "## Selection" in out.read_text()

    def test_excess_grafts_never_reach_disk(self, tmp_path: Path) -> None:
        arena = {
            "record": "arena",
            "human_pick": {
                "winner": "v1",
                "grafts": [{"variant_id": "v2", "part": p} for p in ("api", "tests", "layout")],
                "picked_by": "human",
            },
        }
        change_dir = tmp_path / "c"
        with pytest.raises(GraftLimitExceeded):
            write_findings_file(change_dir=change_dir, descriptors=_descriptors(), arena=arena)
        assert not (change_dir / FINDINGS_FILENAME).exists()

    def test_judge_pick_never_reaches_disk(self, tmp_path: Path) -> None:
        arena = {"record": "arena", "human_pick": {"winner": "v2", "grafts": [], "picked_by": "judge"}}
        change_dir = tmp_path / "c"
        with pytest.raises(ValueError, match="human"):
            write_findings_file(change_dir=change_dir, descriptors=_descriptors(), arena=arena)
        assert not (change_dir / FINDINGS_FILENAME).exists()


class TestDescriptorExtensions:
    def test_model_and_held_out_recorded(self, descriptor_schema: dict) -> None:
        d = _descriptor("v1", model="synthetic-model-a",
                        held_out={"passed": 1, "total": 2, "failed": ["h2"]})
        payload = d.to_dict()
        jsonschema.validate(payload, descriptor_schema)
        assert payload["model"] == "synthetic-model-a"
        assert payload["automated_scores"]["held_out"] == {"passed": 1, "total": 2, "failed": ["h2"]}

    def test_legacy_descriptor_omits_new_fields(self, descriptor_schema: dict) -> None:
        payload = _descriptor("v1").to_dict()
        jsonschema.validate(payload, descriptor_schema)
        assert "held_out" not in payload["automated_scores"]


class TestChangedPaths:
    def test_uses_three_dot_diff_and_dedupes(self) -> None:
        calls = []

        def runner(argv):
            calls.append(list(argv))
            return "b.py\na.py\n\na.py\n"

        assert changed_paths("prototype/x/v1", "main", runner=runner) == ["a.py", "b.py"]
        assert calls == [["git", "diff", "--name-only", "main...prototype/x/v1"]]
