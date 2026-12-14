#!/usr/bin/env python3
"""Deterministic linter for OpenSpec plan artifacts.

Checks one change (``plan_lint.py <change-id>``) or every active change
(``plan_lint.py --all``) for:

* ``proposal.md`` sections listed in ``REQUIRED_PROPOSAL_SECTIONS`` (plus any
  ``--require-section``), present and non-empty;
* ``tasks.md`` numbered tasks carrying ``**Files**`` and ``**Dependencies**``,
  and verification tasks also carrying ``**Spec scenarios**``;
* references that resolve: ``<capability>.<N>`` scenario references, task
  dependencies and ``D<n>`` design decisions;
* every ADDED or MODIFIED requirement having a scenario cited by some task.

With ``--all``, changes listed in the grandfather baseline
(``docs/enforcement/plan-lint-baseline.txt``) only produce warnings, and
``--base-ref`` rejects entries that the baseline at that revision lacks.

Output is ``path:line: severity: rule: message`` (or GitHub annotations with
``--github``). Exit status: 0 no blocking finding, 1 blocking findings,
2 usage error. Standard library only, so the installed skill runs anywhere.
See ``references/plan-lint.md``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

REQUIRED_PROPOSAL_SECTIONS: tuple[str, ...] = ("Why", "What Changes", "Impact")
REQUIRED_TASK_FIELDS: tuple[str, ...] = ("Files", "Dependencies")
VERIFICATION_TASK_FIELDS: tuple[str, ...] = ("Spec scenarios",)
KNOWN_FIELDS: tuple[str, ...] = (
    "Spec scenarios",
    "Contracts",
    "Design decisions",
    "Dependencies",
    "Files",
)
BASELINE_RELPATH = "docs/enforcement/plan-lint-baseline.txt"
CHANGES_RELPATH = "openspec/changes"

ERROR = "error"
WARNING = "warning"

_TASK_RE = re.compile(r"^(\s*)[-*]\s+\[[ xX~-]?\]\s+(\d+(?:\.\d+)+)\.?\s+(.*)$")
_CHECKBOX_RE = re.compile(r"^(\s*)[-*]\s+\[[ xX~-]?\]\s")
_LIST_ITEM_RE = re.compile(r"^\s*[-*]\s")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_BOLD_FIELD_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*([^*]+?):?\*\*:?\s*(.*)$")
_PLAIN_FIELD_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(" + "|".join(re.escape(f) for f in KNOWN_FIELDS) + r")\s*:\s*(.*)$",
    re.IGNORECASE,
)
_VERIFICATION_RE = re.compile(r"\b(test|tests|verify|verification)\b", re.IGNORECASE)
_SCENARIO_REF_RE = re.compile(r"^([a-z0-9][a-z0-9_-]*)\.(\d+)$")
_TASK_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)*$")
_DESIGN_REF_RE = re.compile(r"\bD(\d+)\b")
_PAREN_RE = re.compile(r"\([^)]*\)")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_GEN_BEGIN_RE = re.compile(r"<!--\s*GENERATED:\s*begin\b", re.IGNORECASE)
_GEN_END_RE = re.compile(r"<!--\s*GENERATED:\s*end\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_DELTA_SECTION_RE = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements\b", re.I)
_REQUIREMENT_RE = re.compile(r"^###\s+Requirement:\s*(.+?)\s*$")
_SCENARIO_RE = re.compile(r"^####\s+Scenario:")


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    message: str
    severity: str = ERROR

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.severity}: {self.rule}: {self.message}"

    def annotation(self) -> str:
        message = self.message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return (
            f"::{self.severity} file={self.path},line={self.line},"
            f"title=plan-lint {self.rule}::{message}"
        )


@dataclass
class Task:
    number: str
    title: str
    line: int
    fields: dict[str, tuple[str, int]] = field(default_factory=dict)

    @property
    def is_verification(self) -> bool:
        return bool(_VERIFICATION_RE.search(self.title))


@dataclass
class Requirement:
    capability: str
    name: str
    operation: str
    line: int
    scenarios: list[int] = field(default_factory=list)


@dataclass
class Plan:
    change_dir: Path
    display_root: Path
    proposal: list[str] | None
    tasks_lines: list[str] | None
    tasks: list[Task]
    scenario_counts: dict[str, int]
    requirements: list[Requirement]
    design_text: str | None
    required_sections: tuple[str, ...]

    def rel(self, name: str) -> str:
        path = self.change_dir / name
        try:
            return path.resolve().relative_to(self.display_root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()


# ---------------------------------------------------------------- parsing


def strip_noise(text: str) -> list[str]:
    """Blank out HTML comments, GENERATED blocks and fenced code, keeping line numbers."""
    lines = text.splitlines()
    out: list[str] = []
    in_generated = False
    fence: str | None = None  # opening fence run (e.g. "````") while inside a code block
    for line in lines:
        if in_generated:
            out.append("")
            if _GEN_END_RE.search(line):
                in_generated = False
            continue
        if _GEN_BEGIN_RE.search(line):
            in_generated = True
            out.append("")
            continue
        if fence is not None:
            # CommonMark: only a run of the opener's character, at least as long,
            # with no info string, closes the block.
            closer = _FENCE_RE.match(line)
            if (
                closer
                and closer.group(1)[0] == fence[0]
                and len(closer.group(1)) >= len(fence)
                and not closer.group(2).strip()
            ):
                fence = None
            out.append("")
            continue
        opener = _FENCE_RE.match(line)
        if opener:
            fence = opener.group(1)
            out.append("")
            continue
        out.append(line)
    joined = "\n".join(out)
    joined = _COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), joined)
    return joined.split("\n") if joined else []


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError):
        return None


def parse_tasks(lines: list[str]) -> list[Task]:
    tasks: list[Task] = []
    current: Task | None = None
    indent = 0
    pending: tuple[str, int, bool] | None = None  # (field, line, had inline value)
    for idx, line in enumerate(lines, start=1):
        match = _TASK_RE.match(line)
        if match:
            current = Task(number=match.group(2), title=match.group(3).strip(), line=idx)
            indent = len(match.group(1))
            pending = None
            tasks.append(current)
            continue
        if current is None:
            continue
        box = _CHECKBOX_RE.match(line)
        if _HEADING_RE.match(line) or (box and len(box.group(1)) <= indent):
            current = None
            pending = None
            continue
        name, value = _match_field(line)
        if name is not None:
            current.fields[name] = (value, idx)
            pending = (name, idx, bool(value))  # wrapped lines continue the field
            continue
        if pending is None:
            continue
        fname, fline, inline = pending
        old, _ = current.fields[fname]
        if not line.strip():
            if old:
                pending = None  # a blank line ends a collected multi-line value
            continue
        if inline and _LIST_ITEM_RE.match(line):
            pending = None  # a sibling bullet after an inline value is not a continuation
            continue
        current.fields[fname] = ((old + " " + line.strip()).strip(), fline)
    return tasks


def _match_field(line: str) -> tuple[str | None, str]:
    for regex in (_BOLD_FIELD_RE, _PLAIN_FIELD_RE):
        match = regex.match(line)
        if match:
            raw = match.group(1).strip().rstrip(":")
            for known in KNOWN_FIELDS:
                if raw.lower() == known.lower():
                    return known, match.group(2).strip()
            if regex is _BOLD_FIELD_RE:
                return raw, match.group(2).strip()
    return None, ""


def parse_spec(capability: str, lines: list[str]) -> tuple[int, list[Requirement]]:
    count = 0
    operation = ""
    requirements: list[Requirement] = []
    current: Requirement | None = None
    for idx, line in enumerate(lines, start=1):
        section = _DELTA_SECTION_RE.match(line)
        if section:
            operation = section.group(1).upper()
            current = None
            continue
        req = _REQUIREMENT_RE.match(line)
        if req:
            current = Requirement(capability, req.group(1), operation, idx)
            requirements.append(current)
            continue
        if _SCENARIO_RE.match(line):
            count += 1
            if current is not None:
                current.scenarios.append(count)
    return count, requirements


def load_plan(
    change_dir: Path,
    display_root: Path | None = None,
    required_sections: Iterable[str] = (),
) -> Plan:
    proposal_text = _read(change_dir / "proposal.md")
    tasks_text = _read(change_dir / "tasks.md")
    design_text = _read(change_dir / "design.md")
    tasks_lines = strip_noise(tasks_text) if tasks_text is not None else None
    scenario_counts: dict[str, int] = {}
    requirements: list[Requirement] = []
    specs_dir = change_dir / "specs"
    if specs_dir.is_dir():
        for spec in sorted(specs_dir.glob("*/spec.md")):
            cap = spec.parent.name
            count, reqs = parse_spec(cap, strip_noise(spec.read_text(encoding="utf-8")))
            scenario_counts[cap] = count
            requirements.extend(reqs)
    sections = list(REQUIRED_PROPOSAL_SECTIONS)
    for extra in required_sections:
        if extra not in sections:
            sections.append(extra)
    return Plan(
        change_dir=change_dir,
        display_root=display_root or Path.cwd(),
        proposal=strip_noise(proposal_text) if proposal_text is not None else None,
        tasks_lines=tasks_lines,
        tasks=parse_tasks(tasks_lines) if tasks_lines is not None else [],
        scenario_counts=scenario_counts,
        requirements=requirements,
        design_text=design_text,
        required_sections=tuple(sections),
    )


def _split_refs(value: str) -> list[str]:
    value = _PAREN_RE.sub("", value.replace("`", ""))
    return [tok.strip() for tok in re.split(r"[,;]", value) if tok.strip()]


def _is_none(value: str) -> bool:
    return value.strip().strip(".").lower() in {"none", "n/a", "-"}


# ---------------------------------------------------------------- rules


def rule_missing_artifacts(plan: Plan) -> list[Finding]:
    out = []
    for name, present in (("proposal.md", plan.proposal), ("tasks.md", plan.tasks_lines)):
        if present is None:
            out.append(Finding("missing-artifact", plan.rel(name), 1, f"{name} is missing"))
    if plan.tasks_lines is not None and not plan.tasks:
        out.append(
            Finding(
                "task-structure",
                plan.rel("tasks.md"),
                1,
                "no numbered tasks (expected '- [ ] 1.1 Title' checkbox lines)",
            )
        )
    return out


def rule_proposal_sections(plan: Plan) -> list[Finding]:
    if plan.proposal is None:
        return []
    found: dict[str, tuple[int, bool]] = {}
    current: str | None = None
    for idx, line in enumerate(plan.proposal, start=1):
        heading = _HEADING_RE.match(line)
        if heading and len(heading.group(1)) <= 2:
            current = heading.group(2).strip().lower() if len(heading.group(1)) == 2 else None
            if current is not None and current not in found:
                found[current] = (idx, False)
            continue
        if current is not None and line.strip() and current in found:
            found[current] = (found[current][0], True)
    out = []
    for section in plan.required_sections:
        key = section.lower()
        if key not in found:
            out.append(
                Finding(
                    "proposal-section",
                    plan.rel("proposal.md"),
                    1,
                    f"missing required section '## {section}'",
                )
            )
        elif not found[key][1]:
            out.append(
                Finding(
                    "proposal-section",
                    plan.rel("proposal.md"),
                    found[key][0],
                    f"required section '## {section}' is empty",
                )
            )
    return out


def rule_task_fields(plan: Plan) -> list[Finding]:
    out = []
    for task in plan.tasks:
        needed = list(REQUIRED_TASK_FIELDS)
        if task.is_verification:
            needed = list(VERIFICATION_TASK_FIELDS) + needed
        for name in needed:
            value = task.fields.get(name)
            if value is None or not value[0]:
                kind = "verification task" if name in VERIFICATION_TASK_FIELDS else "task"
                out.append(
                    Finding(
                        "task-field",
                        plan.rel("tasks.md"),
                        task.line,
                        f"{kind} {task.number} has no '**{name}**' field",
                    )
                )
    return out


def rule_scenario_refs(plan: Plan) -> list[Finding]:
    out = []
    for task in plan.tasks:
        value = task.fields.get("Spec scenarios")
        if not value or _is_none(value[0]):
            continue
        for token in _split_refs(value[0]):
            if _is_none(token):
                continue
            match = _SCENARIO_REF_RE.match(token)
            where = (plan.rel("tasks.md"), value[1])
            if not match:
                out.append(
                    Finding(
                        "scenario-ref",
                        *where,
                        f"task {task.number}: '{token}' is not a <capability>.<N> reference",
                    )
                )
                continue
            cap, index = match.group(1), int(match.group(2))
            if cap not in plan.scenario_counts:
                out.append(
                    Finding(
                        "scenario-ref",
                        *where,
                        f"task {task.number}: '{token}' names capability '{cap}' with no "
                        f"specs/{cap}/spec.md in this change",
                    )
                )
            elif not 1 <= index <= plan.scenario_counts[cap]:
                out.append(
                    Finding(
                        "scenario-ref",
                        *where,
                        f"task {task.number}: '{token}' does not resolve; specs/{cap}/spec.md "
                        f"has {plan.scenario_counts[cap]} scenario(s)",
                    )
                )
    return out


def rule_dependency_refs(plan: Plan) -> list[Finding]:
    numbers = {task.number for task in plan.tasks}
    out = []
    for task in plan.tasks:
        value = task.fields.get("Dependencies")
        if not value or _is_none(value[0]):
            continue
        for token in _split_refs(value[0]):
            if _is_none(token):
                continue
            if not _TASK_NUMBER_RE.match(token) or token not in numbers:
                out.append(
                    Finding(
                        "dependency-ref",
                        plan.rel("tasks.md"),
                        value[1],
                        f"task {task.number}: dependency '{token}' is not a task in this file",
                    )
                )
    return out


def rule_design_refs(plan: Plan) -> list[Finding]:
    out = []
    for task in plan.tasks:
        value = task.fields.get("Design decisions")
        if not value:
            continue
        for number in _DESIGN_REF_RE.findall(value[0]):
            ref = f"D{number}"
            if plan.design_text is None or not re.search(rf"\b{ref}\b", plan.design_text):
                reason = "design.md is missing" if plan.design_text is None else "not in design.md"
                out.append(
                    Finding(
                        "design-ref",
                        plan.rel("tasks.md"),
                        value[1],
                        f"task {task.number}: design decision '{ref}' does not resolve ({reason})",
                    )
                )
    return out


def cited_scenarios(plan: Plan) -> set[tuple[str, int]]:
    cited: set[tuple[str, int]] = set()
    for task in plan.tasks:
        value = task.fields.get("Spec scenarios")
        if not value:
            continue
        for token in _split_refs(value[0]):
            match = _SCENARIO_REF_RE.match(token)
            if match:
                cited.add((match.group(1), int(match.group(2))))
    return cited


def rule_requirement_coverage(plan: Plan) -> list[Finding]:
    if plan.tasks_lines is None:
        return []
    cited = cited_scenarios(plan)
    out = []
    for req in plan.requirements:
        if req.operation not in {"ADDED", "MODIFIED"}:
            continue
        if any((req.capability, n) in cited for n in req.scenarios):
            continue
        refs = ", ".join(f"{req.capability}.{n}" for n in req.scenarios) or "none"
        out.append(
            Finding(
                "requirement-coverage",
                plan.rel(f"specs/{req.capability}/spec.md"),
                req.line,
                f"requirement '{req.name}' has no task citing one of its scenarios "
                f"(candidates: {refs})",
            )
        )
    return out


RULES: list[Callable[[Plan], list[Finding]]] = [
    rule_missing_artifacts,
    rule_proposal_sections,
    rule_task_fields,
    rule_scenario_refs,
    rule_dependency_refs,
    rule_design_refs,
    rule_requirement_coverage,
]


def lint_change(
    change_dir: Path,
    display_root: Path | None = None,
    required_sections: Iterable[str] = (),
) -> list[Finding]:
    plan = load_plan(change_dir, display_root, required_sections)
    findings: list[Finding] = []
    for rule in RULES:
        findings.extend(rule(plan))
    return findings


# ---------------------------------------------------------------- baseline


def parse_baseline(text: str) -> dict[str, int]:
    entries: dict[str, int] = {}
    for idx, line in enumerate(text.splitlines(), start=1):
        entry = line.split("#", 1)[0].strip()
        if entry and entry not in entries:
            entries[entry] = idx
    return entries


def active_changes(root: Path) -> list[Path]:
    changes = root / CHANGES_RELPATH
    if not changes.is_dir():
        return []
    return sorted(p for p in changes.iterdir() if p.is_dir() and p.name != "archive")


def baseline_at_ref(root: Path, ref: str, relpath: str) -> dict[str, int] | None:
    """Return the baseline at ``ref``; None when the file does not exist there.

    Raises ValueError when ``ref`` is not a commit.
    """
    verify = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if verify.returncode != 0:
        raise ValueError(f"--base-ref {ref!r} is not a commit in {root}")
    shown = subprocess.run(
        ["git", "-C", str(root), "show", f"{ref}:{relpath}"],
        capture_output=True,
        text=True,
    )
    if shown.returncode != 0:
        return None
    return parse_baseline(shown.stdout)


def lint_all(
    root: Path,
    baseline_path: Path,
    base_ref: str | None = None,
    required_sections: Iterable[str] = (),
) -> tuple[list[Finding], list[str]]:
    """Lint every active change; returns (findings, notes)."""
    notes: list[str] = []
    baseline_text = _read(baseline_path)
    baseline = parse_baseline(baseline_text) if baseline_text is not None else {}
    try:
        baseline_display = baseline_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        baseline_display = baseline_path.as_posix()
    findings: list[Finding] = []
    failing: set[str] = set()
    changes = active_changes(root)
    for change in changes:
        found = lint_change(change, root, required_sections)
        if found:
            failing.add(change.name)
        grandfathered = change.name in baseline
        for item in found:
            findings.append(
                Finding(item.rule, item.path, item.line, item.message, WARNING)
                if grandfathered
                else item
            )
    names = {change.name for change in changes}
    for entry, line in baseline.items():
        if entry not in names:
            findings.append(
                Finding(
                    "baseline-stale",
                    baseline_display,
                    line,
                    f"'{entry}' is not an active change; remove it from the baseline",
                    WARNING,
                )
            )
        elif entry not in failing:
            findings.append(
                Finding(
                    "baseline-stale",
                    baseline_display,
                    line,
                    f"'{entry}' now passes plan lint; remove it from the baseline",
                    WARNING,
                )
            )
    if base_ref:
        try:
            relpath = baseline_path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            relpath = BASELINE_RELPATH
        base = baseline_at_ref(root, base_ref, relpath)
        if base is None:
            notes.append(f"baseline absent at {base_ref}; growth check skipped (first landing)")
        else:
            for entry, line in baseline.items():
                if entry not in base:
                    findings.append(
                        Finding(
                            "baseline-growth",
                            baseline_display,
                            line,
                            f"'{entry}' is not in the baseline at {base_ref}; the baseline "
                            "may only shrink, so fix the plan instead",
                        )
                    )
    notes.append(f"linted {len(changes)} active change(s); {len(baseline)} baselined")
    return findings, notes


# ---------------------------------------------------------------- CLI


def find_root(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / CHANGES_RELPATH).is_dir():
            return candidate
    return start


def resolve_change(root: Path, change_id: str) -> Path | None:
    direct = root / CHANGES_RELPATH / change_id
    if direct.is_dir():
        return direct
    archive = root / CHANGES_RELPATH / "archive"
    if archive.is_dir():
        matches = sorted(archive.glob(f"*-{change_id}"))
        if matches:
            return matches[-1]
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plan_lint.py",
        description="Deterministic linter for OpenSpec plan artifacts.",
    )
    parser.add_argument("change_ids", nargs="*", metavar="CHANGE_ID")
    parser.add_argument(
        "--change-dir",
        action="append",
        default=[],
        type=Path,
        help="lint a change directory by path (repeatable)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="lint every active change, applying the grandfather baseline",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="repository root (default: nearest parent with openspec/changes)",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help=f"baseline file for --all (default: <root>/{BASELINE_RELPATH})",
    )
    parser.add_argument(
        "--base-ref",
        default=None,
        help="with --all, reject baseline entries absent at this revision",
    )
    parser.add_argument(
        "--require-section",
        action="append",
        default=[],
        metavar="NAME",
        help="additional mandatory proposal.md section (repeatable)",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--github", action="store_true", help="emit GitHub annotations")
    output.add_argument("--json", action="store_true", help="emit findings as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = (args.root or find_root(Path.cwd())).resolve()
    if not (args.all or args.change_ids or args.change_dir):
        parser.print_usage(sys.stderr)
        print("plan_lint.py: give CHANGE_ID, --change-dir or --all", file=sys.stderr)
        return 2
    if args.base_ref and not args.all:
        print("plan_lint.py: --base-ref requires --all", file=sys.stderr)
        return 2

    findings: list[Finding] = []
    notes: list[str] = []
    for change_id in args.change_ids:
        change = resolve_change(root, change_id)
        if change is None:
            print(
                f"plan_lint.py: no change '{change_id}' under {root / CHANGES_RELPATH}",
                file=sys.stderr,
            )
            return 2
        findings.extend(lint_change(change, root, args.require_section))
    for change in args.change_dir:
        if not change.is_dir():
            print(f"plan_lint.py: --change-dir {change} is not a directory", file=sys.stderr)
            return 2
        findings.extend(lint_change(change, root, args.require_section))
    if args.all:
        baseline = (args.baseline or root / BASELINE_RELPATH).resolve()
        try:
            more, notes = lint_all(root, baseline, args.base_ref, args.require_section)
        except ValueError as exc:
            print(f"plan_lint.py: {exc}", file=sys.stderr)
            return 2
        findings.extend(more)

    errors = sum(1 for f in findings if f.severity == ERROR)
    warnings = len(findings) - errors
    if args.json:
        print(
            json.dumps(
                {"findings": [asdict(f) for f in findings], "errors": errors, "warnings": warnings},
                indent=2,
            )
        )
    else:
        for item in findings:
            print(item.annotation() if args.github else item.render())
    for note in notes:
        print(f"plan-lint: {note}", file=sys.stderr)
    print(f"plan-lint: {errors} error(s), {warnings} warning(s)", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
