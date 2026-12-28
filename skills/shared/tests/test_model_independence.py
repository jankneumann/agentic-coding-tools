"""Tests for skills.shared.model_independence (the shared cross-family rule)."""
from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

SKILLS_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(SKILLS_ROOT))
from shared import archetype_roster  # noqa: E402
from shared import model_independence as mi  # noqa: E402

# Synthetic roster: every model id here is made up, so a test passing against
# it proves the module reads ids from the file rather than from constants.
FIXTURE_ROSTER = """
    model_aliases:
      claude_code:
        premium: {model: claude-fixture-premium, thinking: high}
      codex:
        premium: {model: gpt-fixture-premium, thinking: high}
      antigravity:
        premium: gemini-fixture-premium
      pi:
        premium: someorg/fixture-premium
      local:
        premium: qwen-fixture-local
    archetypes:
      reviewer:
        write_capable: true
        model: premium
"""


@pytest.fixture()
def roster(tmp_path: Path) -> Path:
    path = tmp_path / "archetypes.yaml"
    path.write_text(textwrap.dedent(FIXTURE_ROSTER).lstrip())
    archetype_roster.clear_archetypes_raw_cache()
    yield path
    archetype_roster.clear_archetypes_raw_cache()


@pytest.mark.parametrize(
    ("vendor", "model", "family"),
    [
        ("claude_code", None, "anthropic"),
        ("codex", None, "openai"),
        ("antigravity", None, "google"),
        ("gemini", None, "google"),
        ("grok", None, "xai"),
        ("pi", None, None),
        (None, None, None),
        ("codex", "claude-anything", "anthropic"),  # model id wins over vendor
        ("pi", "moonshotai/fixture", "moonshot"),  # OpenRouter org slug
        ("pi", "x-ai/fixture", "xai"),
        ("pi", "qwen/fixture", "qwen"),
        ("gemini", "unknown-model", "google"),
    ],
)
def test_model_family(vendor, model, family):
    assert mi.model_family(vendor=vendor, model=model) == family


def test_same_vendor_is_same_family():
    verdict = mi.check_independence([{"vendor": "claude_code"}], {"vendor": "claude_code"})
    assert verdict.status == "same_family"
    assert not verdict.independent


def test_different_vendor_same_family_is_not_independent():
    verdict = mi.check_independence([{"vendor": "gemini"}], {"vendor": "antigravity"})
    assert verdict.status == "same_family"


def test_cross_family_is_independent():
    verdict = mi.check_independence([{"vendor": "claude_code"}], {"vendor": "codex"})
    assert verdict.status == "independent"
    assert verdict.auditor_family == "openai"
    assert verdict.author_families == ["anthropic"]


def test_multi_family_vendor_decided_by_model():
    same = mi.check_independence(
        [{"vendor": "pi", "model": "qwen/a"}], {"vendor": "pi", "model": "qwen/b"}
    )
    assert same.status == "same_family"
    cross = mi.check_independence(
        [{"vendor": "pi", "model": "qwen/a"}], {"vendor": "pi", "model": "moonshotai/b"}
    )
    assert cross.status == "independent"


def test_unknown_family_on_different_vendors_is_unknown():
    verdict = mi.check_independence([{"vendor": "pi"}], {"vendor": "codex"})
    assert verdict.status == "unknown"
    assert "pi" in verdict.reason


def test_no_authors_is_unknown():
    assert mi.check_independence([], {"vendor": "codex"}).status == "unknown"


def test_any_same_family_author_wins():
    verdict = mi.check_independence(
        [{"vendor": "codex"}, {"vendor": "claude_code"}], {"vendor": "claude_code"}
    )
    assert verdict.status == "same_family"


def test_vendor_for_harness():
    assert mi.vendor_for_harness("claude_code_cli") == "claude_code"
    assert mi.vendor_for_harness("pi_cli") == "pi"
    assert mi.vendor_for_harness("nope") is None
    assert mi.vendor_for_harness(None) is None


def test_tier_identity_comes_from_roster(roster: Path):
    identity = mi.resolve_tier_identity("codex", "premium", path=roster)
    assert identity == {
        "provider": "codex",
        "tier": "premium",
        "model": "gpt-fixture-premium",
        "thinking": "high",
        "family": "openai",
    }
    assert mi.archetype_tier("reviewer", path=roster) == "premium"
    assert mi.archetype_tier("no-such-archetype", path=roster) is None


def test_pick_cross_family_provider(roster: Path):
    pick = mi.pick_cross_family_provider(excluded_families=["anthropic"], tier="premium", path=roster)
    assert pick is not None and pick["provider"] == "codex"
    assert pick["model"] == "gpt-fixture-premium"

    only_same = mi.pick_cross_family_provider(
        excluded_families=["anthropic"], tier="premium", available=["claude_code"], path=roster
    )
    assert only_same is None

    # local is never a review lane, even when its family would qualify.
    excluded_all = mi.pick_cross_family_provider(
        excluded_families=["anthropic", "openai", "google", "someorg"],
        tier="premium",
        path=roster,
    )
    assert excluded_all is None


def test_no_model_ids_hardcoded_in_independence_sources():
    """No model id from the real roster appears in the rule's source code."""
    archetype_roster.clear_archetypes_raw_cache()
    ids = set()
    for tiers in archetype_roster.model_aliases().values():
        if isinstance(tiers, dict):
            for entry in tiers.values():
                model = archetype_roster.tier_entry_model(entry)
                if model:
                    ids.add(model)
    assert ids, "expected the real roster to name model ids"
    sources = [
        SKILLS_ROOT / "shared" / "model_independence.py",
        *sorted((SKILLS_ROOT / "audit-choices" / "scripts").glob("*.py")),
    ]
    for source in sources:
        text = source.read_text()
        leaked = sorted(i for i in ids if i in text)
        assert not leaked, f"{source.name} hardcodes model ids {leaked}"
