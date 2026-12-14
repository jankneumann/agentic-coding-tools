"""Optional cross-family judge (design D3).

Spec: skill-workflow "Optional Cross-Family Prototype Judge". The roster is
synthetic: every model id here is made up, so passing proves the judge reads
ids from archetypes.yaml rather than from constants.
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

SKILLS_ROOT = Path(__file__).resolve().parents[2]
SKILL_SCRIPTS = SKILLS_ROOT / "prototype-feature" / "scripts"
for p in (SKILLS_ROOT, SKILL_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from shared import archetype_roster  # noqa: E402

import judge  # noqa: E402

FIXTURE_ROSTER = """
    model_aliases:
      claude_code:
        premium: {model: claude-fixture-premium, thinking: high}
        standard: claude-fixture-standard
      codex:
        premium: {model: gpt-fixture-premium, thinking: high}
        standard: gpt-fixture-standard
      antigravity:
        premium: gemini-fixture-premium
        standard: gemini-fixture-standard
      pi:
        premium: someorg/fixture-premium
      local:
        premium: qwen-fixture-local
    archetypes:
      reviewer:
        write_capable: true
        model: premium
      implementer:
        write_capable: true
        model: standard
"""


@pytest.fixture()
def roster(tmp_path: Path):
    path = tmp_path / "archetypes.yaml"
    path.write_text(textwrap.dedent(FIXTURE_ROSTER).lstrip())
    archetype_roster.clear_archetypes_raw_cache()
    yield path
    archetype_roster.clear_archetypes_raw_cache()


def test_variant_identity_resolves_from_implementer_tier(roster: Path) -> None:
    assert judge.variant_identity("claude_code", archetypes_path=roster) == {
        "vendor": "claude_code",
        "model": "claude-fixture-standard",
    }


def test_judge_from_a_family_no_variant_uses(roster: Path) -> None:
    variants = [judge.variant_identity("claude_code", archetypes_path=roster)] * 3
    sel = judge.select_judge(variants, available=["claude_code", "codex"], archetypes_path=roster)
    assert sel["status"] == "selected"
    assert sel["vendor"] == "codex"
    assert sel["model"] == "gpt-fixture-premium"  # the reviewer tier, from the roster
    assert sel["tier"] == "premium"
    assert sel["family"] == "openai"
    assert sel["independence"]["status"] == "independent"


def test_judge_skips_every_variant_family(roster: Path) -> None:
    variants = [
        {"vendor": "claude_code", "model": "claude-fixture-standard"},
        {"vendor": "codex", "model": "gpt-fixture-standard"},
    ]
    sel = judge.select_judge(variants, archetypes_path=roster)
    assert sel["status"] == "selected"
    assert sel["family"] == "google"


def test_no_independent_judge_available(roster: Path) -> None:
    variants = [{"vendor": "claude_code", "model": "claude-fixture-standard"}]
    sel = judge.select_judge(variants, available=["claude_code"], archetypes_path=roster)
    assert sel["status"] == "unavailable"
    assert "anthropic" in sel["reason"]
    assert "vendor" not in sel


def test_unknown_variant_family_blocks_the_judge(roster: Path) -> None:
    variants = [
        {"vendor": "claude_code", "model": "claude-fixture-standard"},
        {"vendor": "pi", "model": None},  # multi-family lane, no model: undeterminable
    ]
    sel = judge.select_judge(variants, archetypes_path=roster)
    assert sel["status"] == "unavailable"
    assert sel["independence"]["status"] == "unknown"
    assert "unknown" in sel["reason"]


def test_no_variants_is_unavailable(roster: Path) -> None:
    assert judge.select_judge([], archetypes_path=roster)["status"] == "unavailable"


class TestVerdict:
    IDS = ["v1", "v2", "v3"]

    def test_prompt_names_ids_and_asks_for_json(self) -> None:
        text = judge.render_judge_prompt("add-foo", self.IDS)
        assert "v1, v2, v3" in text and "JSON" in text and "advisory" in text

    def test_valid_verdict_recorded(self) -> None:
        out = judge.parse_judge_verdict(
            'Here: ```json\n{"recommendation": "v2", "rationale": "clean seams"}\n```', self.IDS
        )
        assert out == {"status": "recorded", "recommendation": "v2", "rationale": "clean seams", "reason": None}

    @pytest.mark.parametrize(
        "reply",
        ["no json at all", '{"recommendation": "v9"}', '{"recommendation": "all of them"}', "{broken"],
    )
    def test_invalid_verdict_recorded_not_raised(self, reply: str) -> None:
        out = judge.parse_judge_verdict(reply, self.IDS)
        assert out["status"] == "invalid"
        assert out["recommendation"] is None
        assert out["reason"]

    def test_judge_record_shapes(self, roster: Path) -> None:
        assert judge.judge_record(None, None) == {"status": "disabled"}
        unavailable = judge.judge_record({"status": "unavailable", "tier": "premium", "reason": "x"}, None)
        assert unavailable["status"] == "unavailable" and unavailable["reason"] == "x"
        sel = judge.select_judge(
            [{"vendor": "claude_code", "model": "claude-fixture-standard"}],
            available=["codex"],
            archetypes_path=roster,
        )
        rec = judge.judge_record(sel, judge.parse_judge_verdict('{"recommendation":"v2","rationale":"r"}', self.IDS))
        assert rec["status"] == "recorded"
        assert rec["vendor"] == "codex" and rec["family"] == "openai" and rec["recommendation"] == "v2"


def test_judge_module_hardcodes_no_model_ids() -> None:
    archetype_roster.clear_archetypes_raw_cache()
    ids: set[str] = set()
    for tiers in archetype_roster.model_aliases().values():
        if isinstance(tiers, dict):
            for entry in tiers.values():
                model = archetype_roster.tier_entry_model(entry)
                if model:
                    ids.add(model)
    assert ids, "expected the real roster to name model ids"
    for source in sorted(SKILL_SCRIPTS.glob("*.py")):
        text = source.read_text()
        leaked = sorted(i for i in ids if i in text)
        assert not leaked, f"{source.name} hardcodes model ids {leaked}"


def test_judge_defines_no_family_table() -> None:
    text = (SKILL_SCRIPTS / "judge.py").read_text()
    for marker in ("FAMILY_PREFIXES", "VENDOR_FAMILY", '"anthropic"', '"openai"'):
        assert marker not in text, f"judge.py must reuse shared.model_independence, found {marker}"
