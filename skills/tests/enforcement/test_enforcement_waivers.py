"""Waiver guard: a line-level exception needs a rule, a future expiry, an approver
and a reason, or it fails the guard and suppresses nothing.

The waiver marker is assembled at runtime so this file never holds a live waiver
that the repository-wide scan would pick up.
"""

from __future__ import annotations

import datetime as dt
import subprocess

import pytest

TODAY = dt.date(2026, 12, 10)
KNOWN = ["openspec-path-stability", "ci-test-coverage"]


@pytest.fixture(scope="module")
def mark(er) -> str:
    return er.MARKER + ":"


def line(mark: str, *, rule="openspec-path-stability", expires="2027-01-31",
         approver="jan", reason="fixture text quoted from an incident", prefix="# ") -> str:
    parts = [prefix + mark]
    if rule is not None:
        parts.append(f"rule={rule}")
    if expires is not None:
        parts.append(f"expires={expires}")
    if approver is not None:
        parts.append(f"approver={approver}")
    if reason is not None:
        parts.append(f"reason={reason}")
    return " ".join(parts)


# ---- parsing ---------------------------------------------------------------


def test_standalone_comment_covers_the_next_line(er, mark):
    waiver = er.parse_waiver(line(mark), 7, "a.py")
    assert waiver is not None
    assert (waiver.line, waiver.covers) == (7, 8)
    assert waiver.reason == "fixture text quoted from an incident"


def test_trailing_comment_covers_its_own_line(er, mark):
    waiver = er.parse_waiver('x = "value"  ' + line(mark), 3)
    assert waiver is not None
    assert waiver.covers == 3


def test_html_comment_closer_is_not_part_of_the_reason(er, mark):
    waiver = er.parse_waiver("<!-- " + line(mark, prefix="") + " -->", 1)
    assert waiver is not None
    assert waiver.reason == "fixture text quoted from an incident"
    assert waiver.covers == 2


def test_documented_placeholder_example_is_not_a_waiver(er, mark):
    example = line(mark, rule="<rule-id>", expires="<YYYY-MM-DD>", approver="<who>",
                   reason="<why>")
    assert er.parse_waiver(example, 1) is None


def test_line_without_marker_is_ignored(er):
    assert er.parse_waiver("print('nothing to see')", 1) is None


# ---- validity --------------------------------------------------------------


def test_valid_waiver_has_no_problems(er, mark):
    waiver = er.parse_waiver(line(mark), 1)
    assert er.waiver_problems(waiver, TODAY, KNOWN) == []


def test_expiry_today_is_still_valid(er, mark):
    waiver = er.parse_waiver(line(mark, expires=TODAY.isoformat()), 1)
    assert er.waiver_problems(waiver, TODAY, KNOWN) == []


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"expires": "2026-12-09"}, "expired on 2026-12-09"),
        ({"expires": None}, "missing expires"),
        ({"expires": "next-week"}, "malformed expires"),
        ({"expires": "20270131"}, "malformed expires"),
        ({"reason": None}, "missing reason"),
        ({"approver": None}, "missing approver"),
        ({"rule": None}, "missing rule"),
        ({"rule": "no-such-rule"}, "unknown rule 'no-such-rule'"),
    ],
)
def test_invalid_waiver_is_reported(er, mark, overrides, problem):
    waiver = er.parse_waiver(line(mark, **overrides), 1)
    problems = er.waiver_problems(waiver, TODAY, KNOWN)
    assert any(problem in p for p in problems), problems


def test_empty_reason_counts_as_missing(er, mark):
    waiver = er.parse_waiver(line(mark, reason=""), 1)
    assert "missing reason" in er.waiver_problems(waiver, TODAY, KNOWN)


def test_violations_name_file_and_line(er, mark):
    waivers = er.parse_waivers("x\n" + line(mark, expires="2026-01-01") + "\n", "pkg/mod.py")
    assert er.waiver_violations(waivers, KNOWN, TODAY) == [
        "pkg/mod.py:2: waiver expired on 2026-01-01"
    ]


# ---- suppression -----------------------------------------------------------


def test_only_valid_waivers_suppress(er, mark):
    text = "\n".join(
        [
            line(mark),  # 1 -> covers 2
            "offending line two",
            line(mark, expires="2026-01-01"),  # 3 -> expired, covers nothing
            "offending line four",
            line(mark, reason=None),  # 5 -> no reason, covers nothing
            "offending line six",
            line(mark, rule="ci-test-coverage"),  # 7 -> other rule
            "offending line eight",
        ]
    )
    assert er.waived_lines(text, "openspec-path-stability", TODAY) == {2}
    assert er.waived_lines(text, "ci-test-coverage", TODAY) == {8}


# ---- repository scan and CLI -------------------------------------------------


def test_scan_finds_waivers_in_tracked_files(er, mark, tmp_path):
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    (tmp_path / "a.py").write_text("ok\n" + line(mark, expires="2026-01-01") + "\nbad\n")
    (tmp_path / "b.md").write_text(line(mark, prefix="<!-- ") + " -->\n")
    subprocess.run([*git, "add", "a.py", "b.md"], check=True)
    waivers = er.scan_waivers(tmp_path)
    assert sorted((w.path, w.line) for w in waivers) == [("a.py", 2), ("b.md", 1)]
    assert er.waiver_violations(waivers, KNOWN, TODAY) == ["a.py:2: waiver expired on 2026-01-01"]


def test_repository_has_no_invalid_waivers(er, registry, repo_root):
    ids = [r["id"] for r in er.rules_of(registry)]
    assert er.waiver_violations(er.scan_waivers(repo_root), ids, dt.date.today()) == []


def test_waivers_cli_fails_on_expired_waiver(er, mark, tmp_path, repo_root, capsys):
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    (tmp_path / "docs" / "enforcement").mkdir(parents=True)
    (tmp_path / er.REGISTRY_REL).write_text(
        (repo_root / er.REGISTRY_REL).read_text(encoding="utf-8")
    )
    (tmp_path / "a.py").write_text(line(mark, expires="2026-01-01") + "\nx\n")
    subprocess.run([*git, "add", "a.py"], check=True)
    rc = er.main(["--root", str(tmp_path), "waivers", "--today", TODAY.isoformat()])
    assert rc == 1
    assert "a.py:1: waiver expired on 2026-01-01" in capsys.readouterr().out
    rc = er.main(["--root", str(tmp_path), "waivers", "--today", "2025-12-31"])
    assert rc == 0


def test_waivers_cli_rejects_a_malformed_today(er):
    with pytest.raises(SystemExit) as exc:
        er.main(["waivers", "--today", "tomorrow"])
    assert exc.value.code == 2
