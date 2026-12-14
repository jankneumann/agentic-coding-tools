"""Hidden rubric: variant prompts never name how variants are judged.

Spec: skill-workflow "Hidden Rubric for Prototype Variants" (design D1).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parents[2] / "prototype-feature"
SKILL_SCRIPTS = SKILL_DIR / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

from dispatch_variants import (  # noqa: E402
    DEFAULT_ANGLES,
    RubricLeak,
    VariantPlanError,
    assert_prompt_hides_rubric,
    plan_variants,
    render_variant_prompt,
)


def _prompts(change_id: str = "add-foo") -> list[tuple[object, str]]:
    plan = plan_variants(change_id=change_id)
    return [
        (spec, render_variant_prompt(spec, change_id, f"Favour the {spec.angle} design."))
        for spec in plan.variants
    ]


class TestDefaultPrompt:
    @pytest.mark.parametrize(
        "forbidden",
        [r"validate-feature", r"--phase", r"smoke", r"scor(e|es|ed|ing)", r"judge", r"rubric"],
    )
    def test_default_prompts_hide_scoring(self, forbidden: str) -> None:
        for _spec, text in _prompts():
            assert not re.search(forbidden, text, re.IGNORECASE), text

    def test_prompt_keeps_working_context(self) -> None:
        for spec, text in _prompts():
            assert spec.angle in text
            assert "add-foo" in text
            assert spec.worktree_relpath in text
            assert spec.branch in text
            assert "working skeleton" in text
            assert "specs/" in text

    def test_every_default_angle_renders(self) -> None:
        assert {spec.angle for spec, _ in _prompts()} == set(DEFAULT_ANGLES)

    def test_variation_is_included_and_guarded(self) -> None:
        spec = plan_variants(change_id="add-foo").variants[0]
        text = render_variant_prompt(spec, "add-foo", "Keep it tiny.", variation="Prefer terse names.")
        assert "Prefer terse names." in text
        with pytest.raises(RubricLeak):
            render_variant_prompt(spec, "add-foo", "Keep it tiny.", variation="Maximise your score.")


class TestLeakGuard:
    @pytest.mark.parametrize(
        ("angle", "term"),
        [
            ("make sure the smoke phase passes", "smoke"),
            ("optimise for spec coverage", "spec coverage"),
            ("the judge prefers small diffs", "judge"),
            ("run /validate-feature before you stop", "validate-feature"),
            ("pass the held-out tests", "held-out"),
            ("aim for a high Score", "Score"),
            ("expect an evaluation later", "evaluation"),
            ("satisfy the hidden check set", "check set"),
        ],
    )
    def test_angle_naming_the_rubric_is_refused(self, angle: str, term: str) -> None:
        spec = plan_variants(change_id="add-foo").variants[0]
        with pytest.raises(RubricLeak) as exc:
            render_variant_prompt(spec, "add-foo", angle)
        assert exc.value.term.lower() == term.lower()
        assert term.lower() in str(exc.value).lower()

    @pytest.mark.parametrize("ok", ["read the specs/ folder", "scoreboard widget", "smokestack"])
    def test_benign_words_pass(self, ok: str) -> None:
        assert_prompt_hides_rubric(ok)

    def test_blank_angle_refused(self) -> None:
        spec = plan_variants(change_id="add-foo").variants[0]
        with pytest.raises(VariantPlanError):
            render_variant_prompt(spec, "add-foo", "  ")


class TestSkillStep4:
    def _step4(self) -> str:
        text = (SKILL_DIR / "SKILL.md").read_text()
        start = text.index("### 4. ")
        end = text.index("\n### 5. ", start)
        return text[start:end]

    def test_step4_calls_renderer(self) -> None:
        assert "render_variant_prompt" in self._step4()

    def test_step4_prompt_block_has_no_scoring_terms(self) -> None:
        step4 = self._step4()
        blocks = re.findall(r"```.*?\n(.*?)```", step4, re.DOTALL)
        assert blocks, "step 4 must show the dispatch code block"
        for block in blocks:
            assert_prompt_hides_rubric(block)
