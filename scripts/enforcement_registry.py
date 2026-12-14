#!/usr/bin/env python3
"""Rule-to-enforcer registry: validate it, render it, check waivers, prove enforcers.

The registry is ``docs/enforcement/rules.yaml``. Each row names one project rule,
the level that enforces it (``architecture`` > ``types`` > ``lint`` > ``test`` >
``docs``), the enforcer file, and a commit on ``main`` the enforcer is proven to
fail on. ``docs/enforcement/README.md`` is the reader's guide.

Usage
-----

    python scripts/enforcement_registry.py check            # registry structure
    python scripts/enforcement_registry.py render --check   # AGENTS.md table drift
    python scripts/enforcement_registry.py render --write   # regenerate the table
    python scripts/enforcement_registry.py waivers          # waiver guard
    python scripts/enforcement_registry.py prove <rule-id>  # or --all
    python scripts/prove_enforcer.py <rule-id>              # same as prove

Exit codes: 0 clean, 1 violations or a failed proof, 2 usage error.

Escalation is an interface, not data: intervention records cite a rule by
``rule_id`` and the consumer counts them. ``promotion_due()`` answers whether a
caller-supplied count crosses the threshold. Nothing here stores or mines
corrections, and the closed key sets below reject any field that would.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_REL = "docs/enforcement/rules.yaml"
AGENTS_REL = "AGENTS.md"
SCHEMA_VERSION = 1

# Strongest first: fix a rule at the highest level that can hold it.
LEVELS = ("architecture", "types", "lint", "test", "docs")
DOCS_LEVEL = "docs"

TOP_KEYS = frozenset({"schema_version", "escalation", "rules"})
ESCALATION_KEYS = frozenset({"applies_to_level", "threshold", "statement", "interface"})
ROW_REQUIRED = ("id", "statement", "level", "enforcer", "proven_failing_commit", "source")
ROW_KEYS = frozenset(ROW_REQUIRED) | {"prove"}
PROVE_KEYS = frozenset({"select", "expect", "support"})

ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")

TABLE_ID = "enforcement-rules"
BEGIN_MARKER = f"<!-- GENERATED: begin {TABLE_ID} -->"
END_MARKER = f"<!-- GENERATED: end {TABLE_ID} -->"
RENDER_COMMAND = "python scripts/enforcement_registry.py render --write"

# Assembled so this file never contains a live waiver for the guard to find.
MARKER = "enforcement" + "-waiver"
_WAIVER_RE = re.compile(re.escape(MARKER) + r":(?P<body>.*)$")
_COMMENT_ONLY_RE = re.compile(r"^[\s#/*!<\-;]*$")
_COMMENT_CLOSERS = ("-->", "*/")

PYTEST_EXIT_TESTS_FAILED = 1
PROVE_TIMEOUT_SECONDS = 900


class RegistryError(Exception):
    """The registry file is missing or is not a YAML mapping."""


# --------------------------------------------------------------------------
# Loading and validation
# --------------------------------------------------------------------------


def load_registry(root: Path = REPO_ROOT) -> dict[str, Any]:
    import yaml  # deferred: waiver parsing must work without PyYAML

    path = root / REGISTRY_REL
    if not path.is_file():
        raise RegistryError(f"{REGISTRY_REL} not found under {root}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RegistryError(f"{REGISTRY_REL} must be a YAML mapping")
    return data


def rules_of(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    rules = data.get("rules")
    if not isinstance(rules, list):
        return []
    return [r for r in rules if isinstance(r, dict)]


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _validate_escalation(block: Any) -> list[str]:
    if not isinstance(block, dict):
        return ["escalation: missing; the registry must document the escalation rule"]
    problems = [f"escalation: unknown key {k!r}" for k in sorted(set(block) - ESCALATION_KEYS)]
    for key in sorted(ESCALATION_KEYS - set(block)):
        problems.append(f"escalation: missing key {key!r}")
    if block.get("applies_to_level") not in (None, *LEVELS):
        problems.append(f"escalation: applies_to_level {block['applies_to_level']!r} is not a level")
    threshold = block.get("threshold")
    if "threshold" in block and not (isinstance(threshold, int) and threshold >= 1):
        problems.append(f"escalation: threshold {threshold!r} must be a positive integer")
    for key in ("statement", "interface"):
        if key in block and _blank(block[key]):
            problems.append(f"escalation: {key} is empty")
    return problems


def _validate_prove(rid: str, prove: Any, root: Path) -> list[str]:
    if not isinstance(prove, dict):
        return [f"{rid}: prove must be a mapping"]
    problems = [f"{rid}: prove has unknown key {k!r}" for k in sorted(set(prove) - PROVE_KEYS)]
    for key in ("select", "expect"):
        if key in prove and _blank(prove[key]):
            problems.append(f"{rid}: prove.{key} is empty")
    support = prove.get("support", [])
    if not isinstance(support, list):
        problems.append(f"{rid}: prove.support must be a list of paths")
    else:
        for rel in support:
            if not isinstance(rel, str) or not (root / rel).is_file():
                problems.append(f"{rid}: prove.support path {rel!r} does not exist")
    return problems


def validate_rule(rule: Mapping[str, Any], root: Path = REPO_ROOT) -> list[str]:
    """Violations for one row. A row other than docs needs a real enforcer and SHA."""
    rid = rule.get("id") if isinstance(rule.get("id"), str) else "<no id>"
    problems = [f"{rid}: unknown key {k!r}" for k in sorted(set(rule) - ROW_KEYS)]
    for key in ROW_REQUIRED:
        if key not in rule:
            problems.append(f"{rid}: missing key {key!r}")
    if "id" in rule:
        raw_id = rule["id"]
        if not isinstance(raw_id, str):
            # An empty YAML `id:` is None; it would otherwise slip past both
            # this check and the duplicate check, leaving an unaddressable row.
            problems.append(f"{rid}: id must be a kebab-case string, got {raw_id!r}")
        elif not ID_RE.match(raw_id):
            problems.append(f"{rid}: id must be kebab-case")
    if _blank(rule.get("statement")) and "statement" in rule:
        problems.append(f"{rid}: statement is empty")
    level = rule.get("level")
    if "level" in rule and level not in LEVELS:
        problems.append(f"{rid}: level {level!r} is not one of {', '.join(LEVELS)}")
    source = rule.get("source")
    if "source" in rule and (not isinstance(source, str) or not (root / source).is_file()):
        problems.append(f"{rid}: source {source!r} does not exist")

    enforcer = rule.get("enforcer")
    commit = rule.get("proven_failing_commit")
    if level in LEVELS and level != DOCS_LEVEL:
        if _blank(enforcer):
            problems.append(f"{rid}: level {level} needs an enforcer path")
        elif not isinstance(enforcer, str) or not (root / enforcer).is_file():
            problems.append(f"{rid}: enforcer {enforcer!r} does not exist")
        if _blank(commit):
            problems.append(f"{rid}: level {level} needs a proven_failing_commit")
        elif not isinstance(commit, str) or not SHA_RE.match(commit):
            problems.append(f"{rid}: proven_failing_commit {commit!r} is not a full 40-hex SHA")
    elif level == DOCS_LEVEL:
        if not _blank(enforcer) and not (root / str(enforcer)).is_file():
            problems.append(f"{rid}: enforcer {enforcer!r} does not exist")
        if not _blank(commit) and not SHA_RE.match(str(commit)):
            problems.append(f"{rid}: proven_failing_commit {commit!r} is not a full 40-hex SHA")
    if "prove" in rule:
        problems.extend(_validate_prove(rid, rule["prove"], root))
    return problems


def validate_registry(data: Mapping[str, Any], root: Path = REPO_ROOT) -> list[str]:
    problems = [f"top level: unknown key {k!r}" for k in sorted(set(data) - TOP_KEYS)]
    if data.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    problems.extend(_validate_escalation(data.get("escalation")))
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        problems.append("rules: must be a non-empty list")
        return problems
    seen: set[str] = set()
    for index, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            problems.append(f"rules[{index}]: must be a mapping")
            continue
        problems.extend(validate_rule(rule, root))
        rid = rule.get("id")
        if isinstance(rid, str):
            if rid in seen:
                problems.append(f"{rid}: duplicate id")
            seen.add(rid)
    return problems


def find_rule(data: Mapping[str, Any], rule_id: str) -> dict[str, Any] | None:
    return next((r for r in rules_of(data) if r.get("id") == rule_id), None)


# --------------------------------------------------------------------------
# Escalation interface
# --------------------------------------------------------------------------


def promotion_due(
    rule: Mapping[str, Any],
    corrections: int,
    escalation: Mapping[str, Any] | None = None,
) -> bool:
    """True when a rule at the escalation level has been corrected enough times.

    ``corrections`` comes from the caller (intervention records citing this
    rule's id). The registry keeps no count of its own.
    """
    block = escalation or {"applies_to_level": DOCS_LEVEL, "threshold": 2}
    return rule.get("level") == block["applies_to_level"] and corrections >= block["threshold"]


# --------------------------------------------------------------------------
# Generated AGENTS.md table
# --------------------------------------------------------------------------


def _link(rel: str) -> str:
    return f"[`{Path(rel).name}`]({rel})"


def render_table(data: Mapping[str, Any]) -> str:
    lines = [
        f"_Generated from [`{REGISTRY_REL}`]({REGISTRY_REL}); regenerate with "
        f"`{RENDER_COMMAND}`._",
        "",
        "| Rule | Level | Enforcer | Proven failing on |",
        "|------|-------|----------|-------------------|",
    ]
    for rule in rules_of(data):
        rule_cell = f"[{rule['id']}]({rule['source']})"
        enforcer = rule.get("enforcer")
        enforcer_cell = _link(enforcer) if isinstance(enforcer, str) and enforcer else "—"
        commit = rule.get("proven_failing_commit")
        commit_cell = f"`{commit[:12]}`" if isinstance(commit, str) and commit else "—"
        lines.append(f"| {rule_cell} | {rule['level']} | {enforcer_cell} | {commit_cell} |")
    return "\n".join(lines)


def _block_span(text: str) -> tuple[int, int] | None:
    begin = text.find(BEGIN_MARKER)
    end = text.find(END_MARKER)
    if begin < 0 or end < 0 or end < begin:
        return None
    return begin + len(BEGIN_MARKER), end


def apply_table(text: str, table: str) -> str:
    span = _block_span(text)
    if span is None:
        raise RegistryError(f"{AGENTS_REL} lacks the {BEGIN_MARKER} / {END_MARKER} markers")
    start, end = span
    return f"{text[:start]}\n{table}\n{text[end:]}"


def table_drift(agents_text: str, data: Mapping[str, Any]) -> list[str]:
    span = _block_span(agents_text)
    if span is None:
        return [f"{AGENTS_REL}: missing {BEGIN_MARKER} / {END_MARKER} markers"]
    current = agents_text[span[0] : span[1]].strip("\n")
    if current != render_table(data):
        return [
            f"{AGENTS_REL}: rule table differs from {REGISTRY_REL}; run `{RENDER_COMMAND}`"
        ]
    return []


# --------------------------------------------------------------------------
# Waivers
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Waiver:
    path: str
    line: int  # 1-based line holding the comment
    covers: int  # 1-based line it waives
    rule: str | None
    expires: str | None
    approver: str | None
    reason: str | None


def _is_placeholder(value: str | None) -> bool:
    return value is not None and value.startswith("<") and value.endswith(">")


def parse_waiver(line_text: str, lineno: int, path: str = "") -> Waiver | None:
    """Parse one line. ``None`` when it holds no waiver or only a documented example."""
    match = _WAIVER_RE.search(line_text)
    if match is None:
        return None
    body = match.group("body")
    reason: str | None = None
    if "reason=" in body:
        body, reason = body.split("reason=", 1)
        reason = reason.strip()
        for closer in _COMMENT_CLOSERS:
            reason = reason.removesuffix(closer).strip()
    fields: dict[str, str] = {}
    for token in body.split():
        key, sep, value = token.partition("=")
        if sep:
            fields[key] = value
    rule, expires, approver = fields.get("rule"), fields.get("expires"), fields.get("approver")
    if any(_is_placeholder(v) for v in (rule, expires, approver, reason)):
        return None
    standalone = bool(_COMMENT_ONLY_RE.match(line_text[: match.start()]))
    return Waiver(
        path=path,
        line=lineno,
        covers=lineno + 1 if standalone else lineno,
        rule=rule or None,
        expires=expires or None,
        approver=approver or None,
        reason=reason or None,
    )


def parse_waivers(text: str, path: str = "") -> list[Waiver]:
    found = (parse_waiver(t, n, path) for n, t in enumerate(text.splitlines(), start=1))
    return [w for w in found if w is not None]


def waiver_problems(
    waiver: Waiver, today: dt.date, known_ids: Iterable[str] | None = None
) -> list[str]:
    problems: list[str] = []
    if waiver.rule is None:
        problems.append("missing rule")
    elif known_ids is not None and waiver.rule not in set(known_ids):
        problems.append(f"unknown rule {waiver.rule!r}")
    if waiver.expires is None:
        problems.append("missing expires")
    else:
        try:
            expiry = dt.date.fromisoformat(waiver.expires)
        except ValueError:
            problems.append(f"malformed expires {waiver.expires!r} (want YYYY-MM-DD)")
        else:
            if len(waiver.expires) != 10:
                problems.append(f"malformed expires {waiver.expires!r} (want YYYY-MM-DD)")
            elif expiry < today:
                problems.append(f"expired on {waiver.expires}")
    if waiver.approver is None:
        problems.append("missing approver")
    if waiver.reason is None:
        problems.append("missing reason")
    return problems


def waived_lines(text: str, rule_id: str, today: dt.date | None = None) -> set[int]:
    """1-based lines in ``text`` covered by a *valid* waiver for ``rule_id``.

    An invalid waiver (expired, no reason, no approver) suppresses nothing.
    """
    day = today or dt.date.today()
    return {
        w.covers
        for w in parse_waivers(text)
        if w.rule == rule_id and not waiver_problems(w, day, known_ids=[rule_id])
    }


def scan_waivers(root: Path = REPO_ROOT) -> list[Waiver]:
    """Every waiver in tracked text files, found with ``git grep``."""
    proc = subprocess.run(
        ["git", "-C", str(root), "grep", "-nI", "--no-color", "-e", f"{MARKER}:"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise RegistryError(f"git grep failed: {proc.stderr.strip()}")
    waivers: list[Waiver] = []
    for hit in proc.stdout.splitlines():
        path, _, rest = hit.partition(":")
        lineno, _, text = rest.partition(":")
        if not lineno.isdigit():
            continue
        waiver = parse_waiver(text, int(lineno), path)
        if waiver is not None:
            waivers.append(waiver)
    return waivers


def waiver_violations(
    waivers: Sequence[Waiver], known_ids: Iterable[str], today: dt.date
) -> list[str]:
    ids = set(known_ids)
    out: list[str] = []
    for waiver in waivers:
        for problem in waiver_problems(waiver, today, ids):
            out.append(f"{waiver.path}:{waiver.line}: waiver {problem}")
    return out


# --------------------------------------------------------------------------
# prove_enforcer
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ProofResult:
    rule_id: str
    proven: bool
    detail: str
    returncode: int | None = None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )


def _export_commit(root: Path, sha: str, dest: Path) -> None:
    archive = subprocess.Popen(
        ["git", "-C", str(root), "archive", "--format=tar", sha], stdout=subprocess.PIPE
    )
    try:
        subprocess.run(["tar", "-x", "-C", str(dest)], stdin=archive.stdout, check=True)
    finally:
        if archive.stdout is not None:
            archive.stdout.close()
        archive.wait()
    if archive.returncode != 0:
        raise RegistryError(f"git archive {sha} failed")


def _project_dir(export: Path, enforcer: Path) -> Path:
    """Nearest ancestor of the enforcer holding a pyproject.toml, else the export root."""
    for parent in enforcer.parents:
        if parent == export or export not in parent.parents:
            break
        if (parent / "pyproject.toml").is_file():
            return parent
    return export


def prove_rule(
    rule: Mapping[str, Any],
    root: Path = REPO_ROOT,
    *,
    python: str = sys.executable,
    scratch: Path | None = None,
) -> ProofResult:
    """Run today's enforcer against the recorded commit; proven iff it fails there."""
    rid = str(rule.get("id"))
    if rule.get("level") == DOCS_LEVEL:
        return ProofResult(rid, False, "docs-level rule has no enforcer to prove")
    enforcer, sha = rule.get("enforcer"), rule.get("proven_failing_commit")
    if not isinstance(enforcer, str) or not isinstance(sha, str):
        return ProofResult(rid, False, "row lacks an enforcer or a proven_failing_commit")
    if _git(root, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
        return ProofResult(
            rid,
            False,
            f"commit {sha[:12]} is not in local history (shallow clone? "
            "run `git fetch --unshallow`)",
        )
    prove = rule.get("prove") or {}
    overlay = [enforcer, *prove.get("support", [])]
    missing = [rel for rel in overlay if not (root / rel).is_file()]
    if missing:
        return ProofResult(rid, False, f"overlay paths missing from the working tree: {missing}")

    workdir = Path(tempfile.mkdtemp(prefix=f"prove-{rid}-", dir=scratch))
    try:
        _export_commit(root, sha, workdir)
        for rel in overlay:
            target = workdir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, target)
        target = workdir / enforcer
        project = _project_dir(workdir, target)
        cmd = [
            python, "-m", "pytest", str(target.relative_to(project)),
            "-q", "-rf", "-p", "no:cacheprovider",
        ]
        if prove.get("select"):
            cmd += ["-k", str(prove["select"])]
        env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            proc = subprocess.run(
                cmd, cwd=project, capture_output=True, text=True, env=env,
                timeout=PROVE_TIMEOUT_SECONDS, check=False,
            )
        except subprocess.TimeoutExpired:
            return ProofResult(
                rid, False, f"enforcer timed out after {PROVE_TIMEOUT_SECONDS}s on {sha[:12]}"
            )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    output = proc.stdout + proc.stderr
    short = sha[:12]
    if proc.returncode != PYTEST_EXIT_TESTS_FAILED:
        tail = "\n".join(output.strip().splitlines()[-5:])
        return ProofResult(
            rid,
            False,
            f"enforcer did not fail on {short}: pytest exit {proc.returncode} "
            f"(want 1, tests failed)\n{tail}",
            proc.returncode,
        )
    expect = prove.get("expect")
    if expect and expect not in output:
        return ProofResult(
            rid, False, f"enforcer failed on {short} but without {expect!r} in its output",
            proc.returncode,
        )
    return ProofResult(rid, True, f"enforcer fails on {short} as recorded", proc.returncode)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _report(problems: Sequence[str], ok: str) -> int:
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        return 1
    print(ok)
    return 0


def _cmd_check(root: Path, _args: argparse.Namespace) -> int:
    data = load_registry(root)
    return _report(validate_registry(data, root), f"OK {len(rules_of(data))} rules")


def _cmd_render(root: Path, args: argparse.Namespace) -> int:
    data = load_registry(root)
    agents = root / AGENTS_REL
    text = agents.read_text(encoding="utf-8")
    if args.write:
        updated = apply_table(text, render_table(data))
        if updated != text:
            agents.write_text(updated, encoding="utf-8")
        print(f"wrote {AGENTS_REL}")
        return 0
    if args.check:
        return _report(table_drift(text, data), f"OK {AGENTS_REL} table matches the registry")
    print(render_table(data))
    return 0


def _cmd_waivers(root: Path, args: argparse.Namespace) -> int:
    today = args.today or dt.date.today()
    ids = [r["id"] for r in rules_of(load_registry(root)) if isinstance(r.get("id"), str)]
    waivers = scan_waivers(root)
    return _report(waiver_violations(waivers, ids, today), f"OK {len(waivers)} waivers")


def _cmd_prove(root: Path, args: argparse.Namespace) -> int:
    data = load_registry(root)
    if args.all:
        targets = [r for r in rules_of(data) if r.get("level") != DOCS_LEVEL]
    else:
        rule = find_rule(data, args.rule_id)
        if rule is None:
            print(f"unknown rule id {args.rule_id!r}", file=sys.stderr)
            return 2
        targets = [rule]
    failed = 0
    for rule in targets:
        result = prove_rule(rule, root)
        print(f"{'PROVEN' if result.proven else 'FAIL'} {result.rule_id}: {result.detail}")
        failed += not result.proven
    return 1 if failed else 0


def _iso_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"want YYYY-MM-DD, got {value!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate the registry structure")
    render = sub.add_parser("render", help="print, check or write the AGENTS.md table")
    mode = render.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    waivers = sub.add_parser("waivers", help="check every waiver in tracked files")
    waivers.add_argument(
        "--today", type=_iso_date, help="YYYY-MM-DD; defaults to today"
    )
    prove = sub.add_parser("prove", help="prove an enforcer fails on its recorded commit")
    target = prove.add_mutually_exclusive_group(required=True)
    target.add_argument("rule_id", nargs="?")
    target.add_argument("--all", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    handlers = {
        "check": _cmd_check,
        "render": _cmd_render,
        "waivers": _cmd_waivers,
        "prove": _cmd_prove,
    }
    try:
        return handlers[args.command](root, args)
    except RegistryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
