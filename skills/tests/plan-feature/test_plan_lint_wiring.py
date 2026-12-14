"""plan-feature and iterate-on-plan invoke plan_lint and cite its guide."""

from __future__ import annotations

import json
import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2]
PLAN_FEATURE = (SKILLS / "plan-feature" / "SKILL.md").read_text()
ITERATE = (SKILLS / "iterate-on-plan" / "SKILL.md").read_text()


def _section(text: str, heading_prefix: str) -> str:
    start = text.index(heading_prefix)
    nxt = re.search(r"^### ", text[start + len(heading_prefix) :], re.MULTILINE)
    return text[start : start + len(heading_prefix) + nxt.start()] if nxt else text[start:]


def test_plan_feature_step9_runs_linter():
    step9 = _section(PLAN_FEATURE, "### 9. Validate All Artifacts")
    assert 'python3 "<skill-base-dir>/scripts/plan_lint.py" <change-id>' in step9
    assert "references/plan-lint.md" in step9


def test_iterate_on_plan_runs_linter_in_baseline_and_quality_steps():
    invocation = 'python3 "<skill-base-dir>/../plan-feature/scripts/plan_lint.py" $CHANGE_ID'
    assert invocation in _section(ITERATE, "### 3. Run Baseline Validation")
    assert invocation in _section(ITERATE, "### 8. Run Quality Checks")
    assert "references/plan-lint.md" in ITERATE


def test_gates_do_not_mention_linter():
    for text, heading in (
        (PLAN_FEATURE, "### 5. Gate 1: Direction Approval"),
        (PLAN_FEATURE, "### 12. Gate 2: Plan Approval"),
    ):
        assert "plan_lint" not in _section(text, heading)


def test_guide_lives_in_shared_references_library():
    assert (SKILLS / "references" / "plan-lint.md").is_file()


def test_iterate_on_plan_depends_on_plan_feature_at_install():
    manifest = json.loads((SKILLS / "install-manifest.json").read_text())
    assert "plan-feature" in manifest["cross_skill_dependencies"]["iterate-on-plan"]
