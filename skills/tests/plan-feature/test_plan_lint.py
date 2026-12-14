"""Rule tests for skills/plan-feature/scripts/plan_lint.py (plan-artifact-lint 1-9)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

SKILLS_ROOT = Path(__file__).resolve().parents[2]
LINTER_PATH = SKILLS_ROOT / "plan-feature" / "scripts" / "plan_lint.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plan_lint"


def _load_linter():
    spec = importlib.util.spec_from_file_location("plan_lint_under_test", LINTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


plan_lint = _load_linter()


@pytest.fixture
def change(tmp_path: Path) -> Path:
    """A writable copy of the template-shaped fixture."""
    target = tmp_path / "example-parser"
    shutil.copytree(FIXTURES / "template", target)
    return target


def _rules(findings) -> list[str]:
    return [f.rule for f in findings]


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"fixture text not found in {path}: {old!r}"
    path.write_text(text.replace(old, new))


# ------------------------------------------------------------ template


def test_template_shaped_plan_passes(capsys):
    """plan-artifact-lint.5: template-shaped plan has no findings, exit 0."""
    assert plan_lint.lint_change(FIXTURES / "template") == []
    assert plan_lint.main(["--change-dir", str(FIXTURES / "template")]) == 0
    assert "0 error(s)" in capsys.readouterr().err


def test_commented_and_fenced_checkboxes_are_not_tasks():
    plan = plan_lint.load_plan(FIXTURES / "template")
    assert [t.number for t in plan.tasks] == ["1.1", "1.2"]


def test_longer_fence_is_not_closed_by_a_shorter_inner_fence(change):
    """A ````-fenced example containing a ``` example stays fenced to the matching closer."""
    with (change / "tasks.md").open("a") as fh:
        fh.write(
            "\n````markdown\n"
            "```text\n"
            "- [ ] 9.9 example task inside the inner fence\n"
            "```\n"
            "````\n"
            "\n```text\n"
            "~~~\n"
            "- [ ] 8.8 example task after a different-character fence line\n"
            "~~~\n"
            "```python\n"
            "- [ ] 8.9 example task after a fence line with an info string\n"
            "```\n"
            "\n- [ ] 3.1 Real task after the fence\n"
            "  **Dependencies**: 1.2\n"
            "  **Files**: src/after.py\n"
        )
    plan = plan_lint.load_plan(change)
    assert [t.number for t in plan.tasks] == ["1.1", "1.2", "3.1"]
    assert plan_lint.lint_change(change) == []


def test_unnumbered_checkpoint_is_not_a_task():
    plan = plan_lint.load_plan(FIXTURES / "template")
    assert all("Checkpoint" not in t.title for t in plan.tasks)


# ------------------------------------------------------------ proposal sections


def test_missing_impact_section_is_reported(change, capsys):
    """plan-artifact-lint.1: missing Impact -> proposal-section, exit 1."""
    proposal = change / "proposal.md"
    text = proposal.read_text()
    proposal.write_text(text[: text.index("## Impact")])
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["proposal-section"]
    assert "Impact" in findings[0].message
    assert plan_lint.main(["--change-dir", str(change)]) == 1
    assert "proposal-section" in capsys.readouterr().out


def test_empty_section_is_reported(change):
    _edit(
        change / "proposal.md",
        "Configuration files are parsed by hand in three places, and each copy handles\n"
        "comments differently.\n",
        "<!-- 1-2 paragraphs on the problem -->\n",
    )
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["proposal-section"]
    assert "'## Why' is empty" in findings[0].message


def test_caller_added_section_is_enforced(change, capsys):
    """plan-artifact-lint.2: --require-section adds a mandatory heading."""
    assert plan_lint.main(["--change-dir", str(change), "--require-section", "Rollback Plan"]) == 1
    out = capsys.readouterr().out
    assert "proposal-section" in out and "Rollback Plan" in out
    # An existing optional section satisfies the extra requirement.
    assert plan_lint.lint_change(change, required_sections=["Non-Functional Requirements"]) == []


def test_required_sections_are_a_module_constant():
    assert plan_lint.REQUIRED_PROPOSAL_SECTIONS == ("Why", "What Changes", "Impact")


# ------------------------------------------------------------ task fields


def test_verification_task_without_spec_scenarios_is_reported():
    """plan-artifact-lint.3: malformed fixture, test task lacks Spec scenarios."""
    findings = plan_lint.lint_change(FIXTURES / "malformed")
    field = [f for f in findings if f.rule == "task-field"]
    assert len(field) == 1
    assert "1.1" in field[0].message and "Spec scenarios" in field[0].message
    assert field[0].path.endswith("malformed/tasks.md")
    assert field[0].line == 5


def test_task_without_files_is_reported(change):
    """plan-artifact-lint.4: implementation task lacks Files."""
    _edit(change / "tasks.md", "  **Files**: src/parser.py\n", "")
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["task-field"]
    assert "1.2" in findings[0].message and "Files" in findings[0].message


def test_task_without_dependencies_is_reported(change):
    _edit(change / "tasks.md", "  **Dependencies**: 1.1\n", "")
    assert _rules(plan_lint.lint_change(change)) == ["task-field"]


def test_explicit_none_spec_scenarios_is_accepted_but_coverage_still_applies(change):
    _edit(
        change / "tasks.md",
        "  **Spec scenarios**: parser.1 (plain line), parser.2 (malformed line), "
        "parser.3 (trailing comment)\n",
        "  **Spec scenarios**: None\n",
    )
    assert _rules(plan_lint.lint_change(change)) == [
        "requirement-coverage",
        "requirement-coverage",
    ]


def test_multiline_and_plain_field_forms_are_accepted(change):
    _edit(
        change / "tasks.md",
        "  **Files**: src/parser.py\n",
        "  **Files**:\n  - src/parser.py\n  - src/tokenizer.py\n",
    )
    _edit(change / "tasks.md", "  **Dependencies**: 1.1\n", "  Dependencies: 1.1\n")
    assert plan_lint.lint_change(change) == []
    plan = plan_lint.load_plan(change)
    assert plan.tasks[1].fields["Files"][0] == "- src/parser.py - src/tokenizer.py"


def test_wrapped_continuation_after_inline_value_is_kept(change):
    """A field whose value starts on the label line and wraps keeps its wrapped lines."""
    _edit(
        change / "tasks.md",
        "  **Spec scenarios**: parser.1 (plain line), parser.2 (malformed line), "
        "parser.3 (trailing comment)\n",
        "  **Spec scenarios**: parser.1 (plain line), parser.2 (malformed line),\n"
        "  parser.3 (trailing comment)\n",
    )
    _edit(
        change / "tasks.md",
        "  **Dependencies**: None\n",
        "  **Dependencies**: None\n  - a note, not a dependency\n",
    )
    _edit(change / "tasks.md", "  **Dependencies**: 1.1\n", "  **Dependencies**: 1.1,\n  9.9\n")
    plan = plan_lint.load_plan(change)
    assert plan.tasks[0].fields["Spec scenarios"][0].endswith("parser.3 (trailing comment)")
    assert plan.tasks[0].fields["Contracts"][0] == "None"
    assert plan.tasks[0].fields["Dependencies"][0] == "None"
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["dependency-ref"]
    assert "'9.9'" in findings[0].message


def test_missing_tasks_file_and_unnumbered_tasks(change):
    (change / "tasks.md").write_text("# Tasks\n\n- [ ] Define requirements\n- [ ] Write tests\n")
    assert "task-structure" in _rules(plan_lint.lint_change(change))
    (change / "tasks.md").unlink()
    assert "missing-artifact" in _rules(plan_lint.lint_change(change))


# ------------------------------------------------------------ references


def test_unresolvable_scenario_reference_is_reported():
    """plan-artifact-lint.6: parser.7 against a three-scenario spec."""
    findings = plan_lint.lint_change(FIXTURES / "malformed")
    refs = [f for f in findings if f.rule == "scenario-ref"]
    assert len(refs) == 1
    assert "parser.7" in refs[0].message and "3 scenario(s)" in refs[0].message


def test_malformed_and_unknown_capability_references(change):
    _edit(change / "tasks.md", "parser.3 (trailing comment)", "parser.3; parser.2b; lexer.1")
    messages = [f.message for f in plan_lint.lint_change(change) if f.rule == "scenario-ref"]
    assert any("'parser.2b' is not a <capability>.<N>" in m for m in messages)
    assert any("capability 'lexer'" in m for m in messages)


def test_unknown_dependency_is_reported(change):
    """plan-artifact-lint.7: dependency on a task that does not exist."""
    _edit(change / "tasks.md", "  **Dependencies**: 1.1\n", "  **Dependencies**: 1.1, 4.2\n")
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["dependency-ref"]
    assert "'4.2'" in findings[0].message


def test_unknown_design_decision_is_reported(change):
    """plan-artifact-lint.8: D9 is not defined in design.md."""
    _edit(change / "tasks.md", "  **Design decisions**: D2\n", "  **Design decisions**: D2, D9\n")
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["design-ref"]
    assert "'D9'" in findings[0].message


def test_design_reference_without_design_file(change):
    (change / "design.md").unlink()
    assert set(_rules(plan_lint.lint_change(change))) == {"design-ref"}


# ------------------------------------------------------------ coverage


def test_uncovered_requirement_is_reported(change):
    """plan-artifact-lint.9: tasks cite only the first requirement's scenarios."""
    _edit(change / "tasks.md", ", parser.3 (trailing comment)", "")
    findings = plan_lint.lint_change(change)
    assert _rules(findings) == ["requirement-coverage"]
    assert "Strip Comments" in findings[0].message
    assert findings[0].path.endswith("specs/parser/spec.md")


def test_removed_requirement_needs_no_coverage(change):
    spec = change / "specs" / "parser" / "spec.md"
    spec.write_text(
        spec.read_text() + "\n## REMOVED Requirements\n\n### Requirement: Legacy Parsing\n\n"
        "**Reason**: replaced.\n"
    )
    assert plan_lint.lint_change(change) == []


# ------------------------------------------------------------ CLI and extension


def test_json_output_and_usage_errors(change, capsys):
    _edit(change / "tasks.md", "  **Files**: src/parser.py\n", "")
    assert plan_lint.main(["--change-dir", str(change), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["errors"] == 1 and payload["findings"][0]["rule"] == "task-field"
    assert plan_lint.main([]) == 2
    assert plan_lint.main(["--change-dir", str(change / "nope")]) == 2
    assert plan_lint.main(["--root", str(change), "no-such-change"]) == 2
    assert plan_lint.main(["--change-dir", str(change), "--base-ref", "HEAD"]) == 2


def test_rules_are_extensible(change, monkeypatch):
    def rule_always(plan):
        return [plan_lint.Finding("custom", plan.rel("tasks.md"), 1, "custom check")]

    monkeypatch.setattr(plan_lint, "RULES", [*plan_lint.RULES, rule_always])
    assert _rules(plan_lint.lint_change(change)) == ["custom"]
