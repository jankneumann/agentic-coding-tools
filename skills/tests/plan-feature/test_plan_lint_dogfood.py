"""The change that introduced plan_lint passes its own linter."""

from __future__ import annotations

import importlib.util
import sys

from openspec_paths import change_dir, repo_root_from

REPO_ROOT = repo_root_from(__file__, 3)
LINTER_PATH = REPO_ROOT / "skills" / "plan-feature" / "scripts" / "plan_lint.py"


def _load_linter():
    spec = importlib.util.spec_from_file_location("plan_lint_dogfood_under_test", LINTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_linter_change_passes_its_own_lint():
    plan_lint = _load_linter()
    target = change_dir(REPO_ROOT, "add-deterministic-plan-artifact-linter")
    findings = plan_lint.lint_change(target, REPO_ROOT)
    assert findings == [], "\n".join(f.render() for f in findings)
