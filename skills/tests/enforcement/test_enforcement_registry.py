"""Registry guard: structure, registry-backed rows, and the escalation interface.

Each violation class has a self-test that feeds the validator a registry with
exactly that violation, so the guard over the real registry cannot pass by
detecting nothing.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "rule.md").write_text("the rule\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_guard.py").write_text("def test_x():\n    pass\n")
    return tmp_path


def _registry(**row_overrides) -> dict:
    row = {
        "id": "a-rule",
        "statement": "Something holds.",
        "level": "test",
        "enforcer": "tests/test_guard.py",
        "proven_failing_commit": SHA,
        "source": "docs/rule.md",
    }
    row.update(row_overrides)
    return {
        "schema_version": 1,
        "escalation": {
            "applies_to_level": "docs",
            "threshold": 2,
            "statement": "A docs rule corrected twice is flagged for promotion.",
            "interface": "Intervention records cite rule_id.",
        },
        "rules": [row],
    }


def test_valid_registry_passes(er, fake_repo):
    assert er.validate_registry(_registry(), fake_repo) == []


def test_docs_row_needs_no_enforcer(er, fake_repo):
    data = _registry(level="docs", enforcer=None, proven_failing_commit=None)
    assert er.validate_registry(data, fake_repo) == []


@pytest.mark.parametrize("level", ["architecture", "types", "lint", "test"])
def test_missing_enforcer_path_fails(er, fake_repo, level):
    data = _registry(level=level, enforcer="tests/test_gone.py")
    problems = er.validate_registry(data, fake_repo)
    assert any("a-rule" in p and "tests/test_gone.py" in p for p in problems), problems


@pytest.mark.parametrize("level", ["architecture", "types", "lint", "test"])
def test_null_enforcer_fails(er, fake_repo, level):
    problems = er.validate_registry(_registry(level=level, enforcer=None), fake_repo)
    assert any("needs an enforcer" in p for p in problems), problems


@pytest.mark.parametrize("commit", [None, "", "abc1234", SHA.upper(), SHA + "0"])
def test_missing_or_short_failing_commit_fails(er, fake_repo, commit):
    data = _registry(level="lint", proven_failing_commit=commit)
    problems = er.validate_registry(data, fake_repo)
    assert any(p.startswith("a-rule:") and "commit" in p for p in problems), problems


def test_missing_failing_commit_key_fails(er, fake_repo):
    data = _registry()
    del data["rules"][0]["proven_failing_commit"]
    problems = er.validate_registry(data, fake_repo)
    assert any("proven_failing_commit" in p for p in problems), problems


def test_unknown_row_key_fails(er, fake_repo):
    problems = er.validate_registry(_registry(corrections=3), fake_repo)
    assert "a-rule: unknown key 'corrections'" in problems


def test_unknown_top_level_key_fails(er, fake_repo):
    data = _registry()
    data["corrections"] = []
    assert "top level: unknown key 'corrections'" in er.validate_registry(data, fake_repo)


def test_duplicate_id_fails(er, fake_repo):
    data = _registry()
    data["rules"].append(copy.deepcopy(data["rules"][0]))
    assert "a-rule: duplicate id" in er.validate_registry(data, fake_repo)


@pytest.mark.parametrize(
    "overrides, needle",
    [
        ({"id": "Not_Kebab"}, "kebab-case"),
        # An empty YAML `id:` parses as None; neither it nor a number can be
        # addressed by the CLI's string rule id or cited by a waiver.
        ({"id": None}, "<no id>: id must be a kebab-case string, got None"),
        ({"id": 7}, "<no id>: id must be a kebab-case string, got 7"),
        ({"level": "vibes"}, "is not one of"),
        ({"source": "docs/missing.md"}, "source 'docs/missing.md' does not exist"),
        ({"statement": " "}, "statement is empty"),
        ({"prove": {"select": "x", "mystery": 1}}, "prove has unknown key 'mystery'"),
        ({"prove": {"support": ["nope.py"]}}, "prove.support path 'nope.py'"),
    ],
)
def test_structural_violations(er, fake_repo, overrides, needle):
    problems = er.validate_registry(_registry(**overrides), fake_repo)
    assert any(needle in p for p in problems), problems


def test_missing_escalation_block_fails(er, fake_repo):
    data = _registry()
    del data["escalation"]
    problems = er.validate_registry(data, fake_repo)
    assert any(p.startswith("escalation: missing") for p in problems), problems


def test_escalation_rejects_a_store(er, fake_repo):
    data = _registry()
    data["escalation"]["corrections"] = {"a-rule": 2}
    assert "escalation: unknown key 'corrections'" in er.validate_registry(data, fake_repo)


# --- the real registry ------------------------------------------------------


def test_real_registry_is_valid(er, registry, repo_root):
    assert er.validate_registry(registry, repo_root) == []


def test_real_registry_has_registry_backed_rows(er, registry):
    backed = [r for r in er.rules_of(registry) if r["level"] != "docs"]
    assert len(backed) >= 6
    ids = {r["id"] for r in backed}
    assert {"openspec-path-stability", "ci-test-coverage", "skill-loader-frontmatter"} <= ids


def test_real_registry_declares_the_escalation_interface(registry):
    block = registry["escalation"]
    assert block["applies_to_level"] == "docs"
    assert block["threshold"] == 2
    assert "rule_id" in block["interface"]


# --- escalation predicate ---------------------------------------------------


@pytest.mark.parametrize(
    "level, corrections, due",
    [("docs", 2, True), ("docs", 3, True), ("docs", 1, False), ("docs", 0, False),
     ("test", 2, False), ("lint", 5, False)],
)
def test_promotion_due(er, registry, level, corrections, due):
    rule = {"id": "r", "level": level}
    assert er.promotion_due(rule, corrections, registry["escalation"]) is due
    assert er.promotion_due(rule, corrections) is due


def test_cli_check_passes_on_the_real_registry(er, repo_root, capsys):
    assert er.main(["--root", str(repo_root), "check"]) == 0
    assert capsys.readouterr().out.startswith("OK ")
