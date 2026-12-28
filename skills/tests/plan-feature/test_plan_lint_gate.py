"""Repository gate: every active OpenSpec change passes plan_lint or is grandfathered.

This is the enforcer recorded for rule `plan-artifact-lint` in
docs/enforcement/rules.yaml. It is deliberately self-contained (no shared test
helpers) so `scripts/prove_enforcer.py` can run today's copy against a past
commit, where those helpers may not exist.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

TEST_FILE = Path(__file__).resolve()
REPO_ROOT = TEST_FILE.parents[3]
LINTER_PATH = TEST_FILE.parents[2] / "plan-feature" / "scripts" / "plan_lint.py"


def _load_linter():
    spec = importlib.util.spec_from_file_location("plan_lint_gate_under_test", LINTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_active_changes_pass_plan_lint_or_are_grandfathered():
    plan_lint = _load_linter()
    baseline = REPO_ROOT / plan_lint.BASELINE_RELPATH
    findings, _notes = plan_lint.lint_all(REPO_ROOT, baseline)
    errors = [f for f in findings if f.severity == plan_lint.ERROR]
    offenders = sorted(
        {f.path.split("/")[2] for f in errors if f.path.startswith("openspec/changes/")}
    )
    detail = "\n".join(f.render() for f in errors[:40])
    assert not errors, (
        f"{len(errors)} plan-lint error(s) in change(s) not grandfathered by "
        f"{plan_lint.BASELINE_RELPATH}: {', '.join(offenders) or '(baseline)'}\n{detail}\n"
        "Fix the plan (see skills/references/plan-lint.md); never add new entries to the baseline."
    )
