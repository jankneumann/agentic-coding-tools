"""Principle file format: trigger, checkable bar, well-formed optional rule link.

Each negative case writes a file that breaks exactly one part of the format and
asserts ``principle_files.py check`` fails on it with a message naming that part,
so the check is shown to reject the defect rather than merely to run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SEEDED = {
    "test-behaviour-not-wiring",
    "build-the-lever",
    "attack-the-premise",
    "fix-root-causes",
    "subtract-before-you-add",
}


def _check(pf, root: Path) -> list[str]:
    return pf.validate_principles(pf.load_principles(root), pf.registry_rule_ids(root))


def test_seeded_principles_exist_and_pass(pf, repo_root):
    principles = pf.load_principles(repo_root)
    assert {p.stem for p in principles} >= SEEDED
    assert _check(pf, repo_root) == []


def test_readme_is_not_a_principle(pf, repo_root):
    assert "README" not in pf.principle_ids(repo_root)
    assert (repo_root / "docs" / "principles" / "README.md").is_file()


def test_seeded_bars_carry_the_roadmap_wording(pf, repo_root):
    bars = {p.stem: p.meta["bar"] for p in pf.load_principles(repo_root)}
    assert "returned undefined is not a behaviour test" in bars["test-behaviour-not-wiring"]
    assert bars["build-the-lever"].startswith("No script in the diff means")
    assert "census script" in bars["attack-the-premise"]
    assert "2 failed fixes" in bars["attack-the-premise"]


def test_well_formed_file_passes(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle")
    assert _check(pf, fake_root) == []


def test_well_formed_rule_link_passes(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle", extra="rule: openspec-path-stability\n")
    assert _check(pf, fake_root) == []


def _without(template: str, key: str, pid: str = "example-principle") -> str:
    return "".join(
        line
        for line in template.format(pid=pid, extra="").splitlines(keepends=True)
        if not line.startswith(f"{key}:")
    )


def test_missing_bar_is_rejected(pf, fake_root, write_principle, good_principle):
    write_principle(fake_root, "example-principle", text=_without(good_principle, "bar"))
    problems = _check(pf, fake_root)
    assert len(problems) == 1
    assert "missing checkable bar (bar)" in problems[0]


def test_blank_bar_is_rejected(pf, fake_root, write_principle, good_principle):
    text = good_principle.format(pid="example-principle", extra="").replace(
        "bar: The diff contains a test that fails when the example behaviour is removed.",
        'bar: "   "',
    )
    write_principle(fake_root, "example-principle", text=text)
    assert any("missing checkable bar" in p for p in _check(pf, fake_root))


def test_missing_trigger_is_rejected(pf, fake_root, write_principle, good_principle):
    write_principle(fake_root, "example-principle", text=_without(good_principle, "applies_when"))
    problems = _check(pf, fake_root)
    assert len(problems) == 1
    assert "missing trigger (applies_when)" in problems[0]


def test_overlong_bar_is_rejected(pf, fake_root, write_principle, good_principle):
    long_bar = "x" * (pf.BAR_MAX_CHARS + 1)
    text = good_principle.format(pid="example-principle", extra="").replace(
        "The diff contains a test that fails when the example behaviour is removed.", long_bar
    )
    write_principle(fake_root, "example-principle", text=text)
    assert any(f"the cap is {pf.BAR_MAX_CHARS}" in p for p in _check(pf, fake_root))


def test_rule_link_to_unknown_registry_id_is_rejected(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle", extra="rule: no-such-rule-anywhere\n")
    problems = _check(pf, fake_root)
    assert len(problems) == 1
    assert "'no-such-rule-anywhere' is not an id in docs/enforcement/rules.yaml" in problems[0]


@pytest.mark.parametrize("rule", ["Not_Kebab", "[a, b]", "7"])
def test_malformed_rule_link_is_rejected(pf, fake_root, rule, write_principle):
    write_principle(fake_root, "example-principle", extra=f"rule: {rule}\n")
    assert any("malformed rule link" in p for p in _check(pf, fake_root))


def test_id_must_match_file_name(pf, fake_root, write_principle, good_principle):
    write_principle(
        fake_root, "example-principle", text=good_principle.format(pid="other-name", extra="")
    )
    assert any("does not match the file name" in p for p in _check(pf, fake_root))


def test_unknown_key_is_rejected(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle", extra="severity: high\n")
    assert any("unknown frontmatter key 'severity'" in p for p in _check(pf, fake_root))


def test_file_without_frontmatter_is_rejected(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle", text="# Just prose\n\nNo bar here.\n")
    assert any("no YAML frontmatter" in p for p in _check(pf, fake_root))


def test_cli_check_exit_codes(pf, fake_root, capsys, write_principle, good_principle):
    write_principle(fake_root, "example-principle")
    assert pf.main(["--root", str(fake_root), "check"]) == 0
    write_principle(fake_root, "broken-principle", text=_without(good_principle, "bar", "broken-principle"))
    assert pf.main(["--root", str(fake_root), "check"]) == 1
    assert "missing checkable bar" in capsys.readouterr().out


def test_cli_check_fails_with_no_principles(pf, fake_root):
    assert pf.main(["--root", str(fake_root), "check"]) == 1


def test_cli_check_missing_registry_is_usage_error(pf, fake_root, write_principle):
    write_principle(fake_root, "example-principle")
    (fake_root / "docs" / "enforcement" / "rules.yaml").unlink()
    assert pf.main(["--root", str(fake_root), "check"]) == 2
