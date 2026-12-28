"""`Decision.principles` round-trips through markdown, the handoff payload and the schema."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "skills/session-log/scripts"))

from phase_record import Decision, PhaseRecord, parse_markdown  # noqa: E402

SCHEMA = REPO_ROOT / "openspec/contracts/phase-record/schemas/phase-record.schema.json"


def _record(principles: list[str]) -> PhaseRecord:
    return PhaseRecord(
        change_id="example-change",
        phase_name="Implementation",
        agent_type="claude_code",
        summary="Did the thing.",
        decisions=[
            Decision(
                title="Census before the third fix",
                rationale="two fixes shared a premise",
                capability="agent-archetypes",
                principles=principles,
            ),
            Decision(title="Drop the cache", rationale="nothing reads it"),
        ],
    )


def test_markdown_renders_one_span_per_principle_after_other_tags():
    md = _record(["attack-the-premise", "build-the-lever"]).render_markdown()
    line = next(x for x in md.splitlines() if "Census before" in x)
    assert line.index("`architectural: agent-archetypes`") < line.index("`principle:")
    assert "`principle: attack-the-premise` `principle: build-the-lever`" in line


def test_markdown_round_trip_preserves_principles():
    record = _record(["attack-the-premise", "build-the-lever"])
    parsed = parse_markdown(record.render_markdown(), change_id="example-change")
    assert parsed.decisions[0].principles == ["attack-the-premise", "build-the-lever"]
    assert parsed.decisions[0].capability == "agent-archetypes"
    assert parsed.decisions[1].principles == []


def test_handoff_payload_omits_empty_principles_and_round_trips():
    record = _record(["fix-root-causes"])
    payload = record.to_handoff_payload()
    assert payload["decisions"][0]["principles"] == ["fix-root-causes"]
    assert "principles" not in payload["decisions"][1]
    back = PhaseRecord.from_handoff_payload(
        payload, change_id="example-change", phase_name="Implementation"
    )
    assert back.decisions[0].principles == ["fix-root-causes"]
    assert back.decisions[1].principles == []


def test_schema_accepts_principles_and_rejects_bad_ids():
    decision_schema = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]["Decision"]
    validator = jsonschema.Draft202012Validator(decision_schema)
    for d in _record(["fix-root-causes"]).to_handoff_payload()["decisions"]:
        validator.validate(d)
    bad = {"title": "t", "rationale": "r", "principles": ["Not Kebab"]}
    assert list(validator.iter_errors(bad))
    dup = {"title": "t", "rationale": "r", "principles": ["a-b", "a-b"]}
    assert list(validator.iter_errors(dup))


def test_rendered_citations_are_what_the_validator_parses(pf):
    md = _record(["attack-the-premise", "build-the-lever"]).render_markdown()
    cites = pf.parse_citations(md)
    assert [(c.phase, c.decision, c.principle) for c in cites] == [
        ("Implementation", "Census before the third fix", "attack-the-premise"),
        ("Implementation", "Census before the third fix", "build-the-lever"),
    ]
