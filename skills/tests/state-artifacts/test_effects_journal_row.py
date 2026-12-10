"""The effects journal in the durable state-artifacts guide (design D13).

Spec: effects-journal / "Inventory row is complete", "Authority is scoped",
"Rehydration order is unchanged", "Application journal documented as an instance".
"""

from __future__ import annotations

import re

from openspec_paths import repo_root_from

ROOT = repo_root_from(__file__, 3)
GUIDE = ROOT / "docs/guides/state-artifacts.md"
EFFECTS_GUIDE = ROOT / "docs/guides/effects-journal.md"
DOCUMENTATION_INDEX = ROOT / "docs/guides/documentation.md"


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert match, f"section {heading!r} is missing"
    return match.group(1)


def _inventory_rows() -> list[list[str]]:
    rows = []
    for line in _section(GUIDE.read_text(), "Artifact inventory").splitlines():
        if not line.startswith("| ") or line.startswith("| Artifact class") or set(line) <= {
            "|", "-", " "
        }:
            continue
        rows.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return rows


def _effects_row() -> list[str]:
    matches = [row for row in _inventory_rows() if "effects.jsonl" in row[1]]
    assert len(matches) == 1, "exactly one inventory row must name effects.jsonl"
    return matches[0]


def test_inventory_row_is_complete() -> None:
    row = _effects_row()
    assert len(row) == 6
    assert all(cell for cell in row), row
    assert "openspec/changes/<change-id>/effects.jsonl" in row[1]
    assert "effects_journal" in row[2]


def test_authority_is_scoped() -> None:
    authority = _effects_row()[3]
    assert "did this effect happen?" in authority
    lowered = authority.lower()
    for state in ("phase", "package status", "roadmap position"):
        assert state in lowered, state
    assert "never derived" in lowered or "not derived" in lowered


def test_missing_cell_says_absence_is_valid_and_corruption_fails_closed() -> None:
    missing = _effects_row()[5].lower()
    assert "absence is valid" in missing
    assert "corrupt" in missing and "line number" in missing


def test_effect_resolution_section_follows_writer_ordering() -> None:
    text = GUIDE.read_text()
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert "Effect resolution" in headings
    assert headings.index("Effect resolution") == headings.index("Writer ordering") + 1
    section = " ".join(_section(text, "Effect resolution").split()).lower()
    assert "only immediately before performing an effect" in section
    assert "resolving an interrupted effect" in section
    assert "after loop state has identified the phase" in section
    assert "effects-journal.md" in section


def test_rehydration_order_keeps_eight_steps() -> None:
    steps = re.findall(r"^(\d+)\. ", _section(GUIDE.read_text(), "Canonical rehydration order"),
                       re.M)
    assert steps == [str(n) for n in range(1, 9)]
    assert "effects" not in _section(GUIDE.read_text(), "Canonical rehydration order").lower()


def test_application_journal_documented_as_an_instance() -> None:
    text = EFFECTS_GUIDE.read_text()
    headings = re.findall(r"^#+ (.+)$", text, re.M)
    [heading] = [h for h in headings if "application_journal" in h]
    section = text.split(heading, 1)[1]
    rows = {
        cells[0]: cells[1]
        for line in section.splitlines()
        if line.startswith("| ")
        for cells in [[c.strip() for c in line.strip().strip("|").split(" | ")]]
        if len(cells) == 2
    }
    assert rows.get("`effects_applied`") == "`completed`"
    assert rows.get("`result_bound`") == "`requested`"


def test_effects_guide_covers_the_operator_contract() -> None:
    text = EFFECTS_GUIDE.read_text()
    lowered = " ".join(text.split()).lower()
    for needle in (
        "never commits or pushes itself",
        "release_quarantine",
        "effects_journal.py status",
        "effects_journal.py release",
        "verify_then_skip",
        "never_replay",
        "replayable",
        "operation_digest",
    ):
        assert needle in lowered, needle
    for kind in ("git_push", "pr_create", "pr_merge", "pr_update", "deploy", "teardown",
                 "issue_comment", "coordinator_mutation", "notification"):
        assert f"`{kind}`" in text, kind


def test_documentation_index_links_the_guide() -> None:
    assert "(effects-journal.md)" in DOCUMENTATION_INDEX.read_text()
