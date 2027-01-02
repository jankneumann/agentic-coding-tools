"""The hand-curated groups and the two discovery conventions must agree."""

import re
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
CATALOGUE = (ROOT / "docs/skills-catalogue.md").read_text()


def test_catalogue_covers_each_skill_once_with_its_actual_visibility():
    expected = {}
    for path in (ROOT / "skills").glob("*/SKILL.md"):
        meta = yaml.safe_load(path.read_text().split("---", 2)[1])
        public = meta.get("user_invocable", True)
        assert isinstance(public, bool)
        assert meta.get("user-invocable", True) is public, path
        expected[path.parent.name] = "★" if public else "·"

    rows = re.findall(r"^\| ([★·]) `([\w-]+)` \|", CATALOGUE, re.M)
    assert Counter(rows) == Counter((mark, name) for name, mark in expected.items())


def test_quick_map_counts_match_groups():
    groups = {}
    for section in CATALOGUE.split("\n## ")[1:]:
        name, _, body = section.partition("\n")
        counts = Counter(re.findall(r"^\| ([★·]) `", body, re.M))
        if counts:
            groups[name] = counts
    quick_map = re.findall(r"^\| \[([^\]]+)\]\(#[^)]*\) \| .* \| (\d+) \|$", CATALOGUE, re.M)
    assert {name: int(n) for name, n in quick_map} == {
        name: counts.total() for name, counts in groups.items()
    }
    total = sum(groups.values(), Counter())
    assert (
        f"**{total.total()} skills total.** **{total['★']} user-invocable**, {total['·']} orchestrator-only."
        in CATALOGUE
    )
