"""Contract tests for arena-record.schema.json and the additive arena fields
on the variant-descriptor and synthesis-plan schemas."""

from __future__ import annotations

import copy

import jsonschema
import pytest


def _ok(schema: dict, doc: dict) -> None:
    jsonschema.Draft202012Validator(schema).validate(doc)


def _bad(schema: dict, doc: dict) -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(schema).validate(doc)


def test_schema_is_valid_draft_2020_12(arena_record_schema: dict) -> None:
    jsonschema.Draft202012Validator.check_schema(arena_record_schema)


def test_valid_record(arena_record_schema: dict, valid_arena_record: dict) -> None:
    _ok(arena_record_schema, valid_arena_record)


def test_held_out_may_be_null_and_judge_disabled(
    arena_record_schema: dict, valid_arena_record: dict
) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["held_out"] = None
    doc["judge"] = {"status": "disabled"}
    _ok(arena_record_schema, doc)


def test_third_graft_rejected(arena_record_schema: dict, valid_arena_record: dict) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["human_pick"]["grafts"] = [
        {"variant_id": "v2", "part": "api"},
        {"variant_id": "v2", "part": "tests"},
        {"variant_id": "v3", "part": "retry-helper"},
    ]
    _bad(arena_record_schema, doc)


@pytest.mark.parametrize("picker", ["judge", "model", ""])
def test_pick_must_be_human(arena_record_schema: dict, valid_arena_record: dict, picker) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["human_pick"]["picked_by"] = picker
    _bad(arena_record_schema, doc)


def test_rubric_must_be_hidden(arena_record_schema: dict, valid_arena_record: dict) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["rubric"]["visibility"] = "shown"
    _bad(arena_record_schema, doc)


def test_unknown_judge_status_rejected(arena_record_schema: dict, valid_arena_record: dict) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["judge"]["status"] = "decided"
    _bad(arena_record_schema, doc)


def test_divergence_metric_fixed(arena_record_schema: dict, valid_arena_record: dict) -> None:
    doc = copy.deepcopy(valid_arena_record)
    doc["divergence"]["metric"] = "cosine"
    _bad(arena_record_schema, doc)


def test_legacy_descriptor_still_valid(
    variant_descriptor_schema: dict, valid_descriptor: dict
) -> None:
    _ok(variant_descriptor_schema, valid_descriptor)


def test_descriptor_held_out_and_model(
    variant_descriptor_schema: dict, valid_descriptor: dict
) -> None:
    doc = copy.deepcopy(valid_descriptor)
    doc["model"] = "synthetic-model-a"
    doc["automated_scores"]["held_out"] = {"passed": 1, "total": 2, "failed": ["h2"]}
    _ok(variant_descriptor_schema, doc)
    doc["automated_scores"]["held_out"] = {"passed": 1}
    _bad(variant_descriptor_schema, doc)


def test_legacy_synthesis_plan_still_valid(
    synthesis_plan_schema: dict, valid_synthesis_plan: dict
) -> None:
    _ok(synthesis_plan_schema, valid_synthesis_plan)


def test_synthesis_plan_arena_fields(
    synthesis_plan_schema: dict, valid_synthesis_plan: dict
) -> None:
    doc = copy.deepcopy(valid_synthesis_plan)
    doc["winner"] = "v1"
    doc["grafts"] = [{"variant_id": "v2", "part": "api"}]
    doc["divergence"] = {"score": None, "threshold": 0.7, "reframe": False}
    _ok(synthesis_plan_schema, doc)
    doc["grafts"] = [{"variant_id": f"v{i}", "part": "x"} for i in (2, 3, 4)]
    _bad(synthesis_plan_schema, doc)
