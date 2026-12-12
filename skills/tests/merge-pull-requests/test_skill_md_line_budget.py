"""SKILL.md files touched by stack-prefix landing stay line-neutral.

New detail about stack landing and the Gate.MERGE verified head lives in
``references/`` pages; each SKILL.md only links to them. These budgets are the
line counts before that work; raise one only with a deliberate decision to
grow the always-loaded skill text.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2]

LINE_BUDGETS = {
    "autopilot": 1062,
    "cleanup-feature": 764,
    "merge-pull-requests": 1128,
}

REFERENCES = {
    "autopilot": "references/merge-evidence.md",
    "cleanup-feature": "references/verified-head-merge.md",
    "merge-pull-requests": "references/stack-prefix.md",
}


@pytest.mark.parametrize("skill", sorted(LINE_BUDGETS))
def test_skill_md_stays_within_its_line_budget(skill: str) -> None:
    lines = (SKILLS / skill / "SKILL.md").read_text().count("\n")
    assert lines <= LINE_BUDGETS[skill], (
        f"{skill}/SKILL.md grew to {lines} lines (budget {LINE_BUDGETS[skill]}); "
        "move the detail into references/"
    )


@pytest.mark.parametrize("skill", sorted(REFERENCES))
def test_skill_md_links_its_reference_page(skill: str) -> None:
    page = REFERENCES[skill]
    assert (SKILLS / skill / page).is_file()
    assert page in (SKILLS / skill / "SKILL.md").read_text()


@pytest.mark.parametrize("skill", sorted(REFERENCES))
def test_reference_page_links_resolve(skill: str) -> None:
    page = SKILLS / skill / REFERENCES[skill]
    for target in re.findall(r"\]\(([^)#\s]+\.md)\)", page.read_text()):
        assert (page.parent / target).resolve().is_file(), f"{page.name} links to missing {target}"
