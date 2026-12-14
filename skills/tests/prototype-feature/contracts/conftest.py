"""Shared fixtures for prototype-feature contract schema tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

# Contracts live in the stable, capability-scoped location (openspec/contracts/)
# so they survive archival of the originating change. See openspec/contracts/README.md.
SCHEMA_DIR = (
    Path(__file__).resolve().parents[4]
    / "openspec"
    / "contracts"
    / "prototyping"
    / "schemas"
)


@pytest.fixture(scope="session")
def variant_descriptor_schema() -> dict:
    return json.loads((SCHEMA_DIR / "variant-descriptor.schema.json").read_text())


@pytest.fixture(scope="session")
def synthesis_plan_schema() -> dict:
    return json.loads((SCHEMA_DIR / "synthesis-plan.schema.json").read_text())


@pytest.fixture()
def valid_descriptor() -> dict:
    """A canonical VariantDescriptor that satisfies every required field."""
    return {
        "variant_id": "v1",
        "angle": "simplest",
        "vendor": "claude-opus-4-6",
        "branch": "prototype/add-prototyping-stage/v1",
        "automated_scores": {
            "smoke": {"pass": True, "report": "all checks green"},
            "spec": {"covered": 4, "total": 5, "missing": ["scenario-3"]},
        },
        "human_picks": {
            "data_model": True,
            "api": False,
            "tests": True,
            "layout": False,
        },
        "synthesis_hint": "prefer this variant's data model for convergence",
    }


@pytest.fixture()
def valid_synthesis_plan() -> dict:
    """A canonical SynthesisPlan covering all four aspects with a finding."""
    return {
        "change_id": "add-prototyping-stage",
        "per_aspect_picks": {
            "data_model": {"source": "v1", "rationale": "cleanest VariantDescriptor decomposition"},
            "api": {"source": "v2"},
            "tests": {"source": "rewrite", "rationale": "none of the variants test edge cases"},
            "layout": {"source": "v3"},
        },
        "recommended_findings": [
            {
                "type": "convergence.prefer-variant-data-model",
                "criticality": "high",
                "description": "Variant v1's nested automated_scores structure is the canonical shape.",
                "source_variants": ["v1"],
            }
        ],
        "synthesis_notes": "v1 wins on data model; v2 on API; v3 on layout; tests need fresh authoring.",
    }


@pytest.fixture(scope="session")
def arena_record_schema() -> dict:
    return json.loads((SCHEMA_DIR / "arena-record.schema.json").read_text())


@pytest.fixture()
def valid_arena_record() -> dict:
    """A synthetic ArenaRecord: held-out scored, judge recorded, human pick decides."""
    return {
        "record": "arena",
        "rubric": {"visibility": "hidden"},
        "held_out": {
            "sha256": "0" * 64,
            "sealed_at": "2026-01-01T00:00:00Z",
            "scored_at": "2026-01-01T01:00:00Z",
            "check_ids": ["h1", "h2"],
            "results": {
                "v1": {"passed": 2, "total": 2, "failed": []},
                "v2": {"passed": 1, "total": 2, "failed": ["h2"]},
            },
        },
        "judge": {
            "status": "recorded",
            "vendor": "synthetic-vendor-b",
            "model": "synthetic-model-b",
            "tier": "premium",
            "family": "family-b",
            "independence": {"status": "independent"},
            "recommendation": "v2",
            "rationale": "cleaner API seam",
            "reason": None,
        },
        "human_pick": {
            "winner": "v1",
            "grafts": [{"variant_id": "v2", "part": "api"}],
            "picked_by": "human",
        },
        "divergence": {
            "metric": "mean-pairwise-jaccard",
            "threshold": 0.7,
            "score": 0.5,
            "changed_paths": {"v1": ["a.py", "b.py"], "v2": ["b.py", "c.py"]},
        },
    }
