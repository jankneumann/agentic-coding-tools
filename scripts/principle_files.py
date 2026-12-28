#!/usr/bin/env python3
"""Principle files: lint them, index them in AGENTS.md, validate citations.

A principle is one file, ``docs/principles/<id>.md``, whose YAML frontmatter
states when it applies (``applies_when``) and a bar a reviewer or script can
check in a diff (``bar``), optionally linked to a row of the rule registry
(``rule``, an id in ``docs/enforcement/rules.yaml``). ``docs/principles/README.md``
is the reader's guide.

Usage
-----

    python scripts/principle_files.py check                  # file format + rule links
    python scripts/principle_files.py render --check         # AGENTS.md index drift
    python scripts/principle_files.py render --write         # regenerate the index
    python scripts/principle_files.py citations <session-log.md> [--phase NAME]
                                                [--transcript session.jsonl]
    python scripts/principle_files.py citations --all        # every change's session log

Exit codes: 0 clean, 1 violations, 2 usage error.

A citation is a ``principle: <id>`` tag span on a session-log Decision line. It
must name an existing principle. Given the session's transcript, it must also
name one the session read: a tool call whose input references
``docs/principles/<id>.md``. The bar injected into an archetype prompt is not a
read. Without a transcript the read check is reported as not evaluated.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
PRINCIPLES_REL = "docs/principles"
AGENTS_REL = "AGENTS.md"
README_NAME = "README.md"

REQUIRED_KEYS = ("id", "title", "applies_when", "bar")
ALLOWED_KEYS = frozenset(REQUIRED_KEYS) | {"rule"}
BAR_MAX_CHARS = 200

INDEX_ID = "principles-index"
BEGIN_MARKER = f"<!-- GENERATED: begin {INDEX_ID} -->"
END_MARKER = f"<!-- GENERATED: end {INDEX_ID} -->"
RENDER_COMMAND = "python scripts/principle_files.py render --write"

# Same shape phase_record.py renders and parses (skills/session-log).
_PHASE_RE = re.compile(r"^## Phase:\s*(?P<name>.+?)\s*(?:\(\d{4}-\d{2}-\d{2}\))?\s*$")
_DECISION_RE = re.compile(r"^(\d+)\.\s*\*\*(?P<title>.+?)\*\*(?P<tags>(?:\s+`[^`]+`)*)\s+—\s+.+$")
_TAG_RE = re.compile(r"`([^:`]+):\s*([^`]+)`")
_FRONTMATTER_RE = re.compile(r"\A---\n(?P<body>.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
TOOL_CALL_TYPES = frozenset({"tool_use", "function_call", "custom_tool_call"})
TOOL_INPUT_KEYS = ("input", "arguments", "tool_input")


class PrincipleError(Exception):
    """A required file is missing or unreadable."""


def _registry_module() -> ModuleType:
    """Load ri-05's ``enforcement_registry`` by path (``scripts/`` is not a package)."""
    name = "enforcement_registry"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / "enforcement_registry.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# --------------------------------------------------------------------------
# Loading and validation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Principle:
    path: Path
    meta: dict[str, Any] | None  # None: no parseable frontmatter
    error: str | None = None

    @property
    def stem(self) -> str:
        return self.path.stem


def principle_paths(root: Path = REPO_ROOT) -> list[Path]:
    directory = root / PRINCIPLES_REL
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob("*.md") if p.name != README_NAME)


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str | None]:
    import yaml

    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return None, "no YAML frontmatter (file must start with a --- block)"
    try:
        data = yaml.safe_load(match.group("body"))
    except yaml.YAMLError as exc:
        return None, f"frontmatter is not valid YAML: {exc}"
    if not isinstance(data, dict):
        return None, "frontmatter must be a YAML mapping"
    return data, None


def load_principle(path: Path) -> Principle:
    meta, error = parse_frontmatter(path.read_text(encoding="utf-8"))
    return Principle(path=path, meta=meta, error=error)


def load_principles(root: Path = REPO_ROOT) -> list[Principle]:
    return [load_principle(p) for p in principle_paths(root)]


def _blank(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def validate_principle(p: Principle, rule_ids: Iterable[str]) -> list[str]:
    rel = f"{PRINCIPLES_REL}/{p.path.name}"
    if p.meta is None:
        return [f"{rel}: {p.error}"]
    meta = p.meta
    problems = [f"{rel}: unknown frontmatter key {k!r}" for k in sorted(set(meta) - ALLOWED_KEYS)]
    id_re = _registry_module().ID_RE
    pid = meta.get("id")
    if _blank(pid):
        problems.append(f"{rel}: missing id")
    elif not id_re.match(pid):
        problems.append(f"{rel}: id {pid!r} is not kebab-case")
    elif pid != p.stem:
        problems.append(f"{rel}: id {pid!r} does not match the file name {p.stem!r}")
    if _blank(meta.get("title")):
        problems.append(f"{rel}: missing title")
    if _blank(meta.get("applies_when")):
        problems.append(f"{rel}: missing trigger (applies_when)")
    bar = meta.get("bar")
    if _blank(bar):
        problems.append(f"{rel}: missing checkable bar (bar)")
    elif len(bar.strip()) > BAR_MAX_CHARS:
        problems.append(f"{rel}: bar is {len(bar.strip())} chars; the cap is {BAR_MAX_CHARS}")
    if "rule" in meta:
        rule = meta["rule"]
        if not isinstance(rule, str) or not id_re.match(rule):
            problems.append(f"{rel}: malformed rule link {rule!r} (want a kebab-case rules.yaml id)")
        elif rule not in set(rule_ids):
            problems.append(
                f"{rel}: rule link {rule!r} is not an id in docs/enforcement/rules.yaml"
            )
    return problems


def registry_rule_ids(root: Path = REPO_ROOT) -> list[str]:
    er = _registry_module()
    try:
        data = er.load_registry(root)
    except er.RegistryError as exc:
        raise PrincipleError(str(exc)) from exc
    return [r["id"] for r in er.rules_of(data) if isinstance(r.get("id"), str)]


def validate_principles(principles: Sequence[Principle], rule_ids: Iterable[str]) -> list[str]:
    ids = list(rule_ids)
    problems: list[str] = []
    for p in principles:
        problems.extend(validate_principle(p, ids))
    return problems


def principle_ids(root: Path = REPO_ROOT) -> set[str]:
    """Ids a citation may name: the file stems under docs/principles."""
    return {p.stem for p in principle_paths(root)}


# --------------------------------------------------------------------------
# AGENTS.md index
# --------------------------------------------------------------------------


def render_index(principles: Sequence[Principle]) -> str:
    links = [f"[{p.stem}]({PRINCIPLES_REL}/{p.path.name})" for p in principles]
    return " · ".join(links)


def _index_span(text: str) -> tuple[int, int] | None:
    begin = text.find(BEGIN_MARKER)
    end = text.find(END_MARKER)
    if begin < 0 or end < 0 or end < begin:
        return None
    return begin + len(BEGIN_MARKER), end


def apply_index(text: str, index: str) -> str:
    span = _index_span(text)
    if span is None:
        raise PrincipleError(f"{AGENTS_REL} lacks the {BEGIN_MARKER} / {END_MARKER} markers")
    start, end = span
    return f"{text[:start]}{index}{text[end:]}"


def index_drift(agents_text: str, principles: Sequence[Principle]) -> list[str]:
    span = _index_span(agents_text)
    if span is None:
        return [f"{AGENTS_REL} lacks the {BEGIN_MARKER} / {END_MARKER} markers"]
    current = agents_text[span[0] : span[1]]
    if current != render_index(principles):
        return [f"{AGENTS_REL} principle index is out of date; run `{RENDER_COMMAND}`"]
    return []


# --------------------------------------------------------------------------
# Citations
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Citation:
    phase: str
    decision: str
    principle: str
    line: int


def parse_citations(text: str) -> list[Citation]:
    citations: list[Citation] = []
    phase = ""
    for lineno, line in enumerate(text.splitlines(), start=1):
        heading = _PHASE_RE.match(line)
        if heading:
            phase = heading.group("name")
            continue
        decision = _DECISION_RE.match(line.strip())
        if not decision:
            continue
        for key, value in _TAG_RE.findall(decision.group("tags")):
            if key.strip() == "principle":
                citations.append(
                    Citation(phase, decision.group("title").strip(), value.strip(), lineno)
                )
    return citations


def _tool_call_inputs(node: Any) -> Iterator[str]:
    """Yield the serialized input of every tool call found anywhere in *node*."""
    if isinstance(node, Mapping):
        kind = node.get("type")  # a JSON schema's `type` can be a list or an object
        if isinstance(kind, str) and kind in TOOL_CALL_TYPES:
            for key in TOOL_INPUT_KEYS:
                if key in node:
                    value = node[key]
                    yield value if isinstance(value, str) else json.dumps(value)
        for value in node.values():
            yield from _tool_call_inputs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _tool_call_inputs(value)


def principles_read(transcript: Path, candidates: Iterable[str]) -> set[str]:
    """Return the subset of *candidates* whose file a tool call in *transcript* referenced."""
    wanted = {pid: f"{PRINCIPLES_REL}/{pid}.md" for pid in candidates}
    found: set[str] = set()
    with transcript.open(encoding="utf-8") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            for text in _tool_call_inputs(event):
                for pid, needle in wanted.items():
                    if needle in text:
                        found.add(pid)
    return found


def citation_problems(
    citations: Sequence[Citation],
    known: set[str],
    read: set[str] | None,
    source: str,
) -> list[str]:
    problems: list[str] = []
    for c in citations:
        where = f"{source}:{c.line} (phase {c.phase or '?'}, decision {c.decision!r})"
        if c.principle not in known:
            problems.append(f"{where}: cites unknown principle {c.principle!r}")
        elif read is not None and c.principle not in read:
            problems.append(
                f"{where}: cites {c.principle!r} but the session never read "
                f"{PRINCIPLES_REL}/{c.principle}.md"
            )
    return problems


def session_logs(root: Path = REPO_ROOT) -> list[Path]:
    return sorted((root / "openspec" / "changes").glob("**/session-log.md"))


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
    principles = load_principles(root)
    if not principles:
        return _report([f"no principle files under {PRINCIPLES_REL}/"], "")
    problems = validate_principles(principles, registry_rule_ids(root))
    return _report(problems, f"OK {len(principles)} principles")


def _cmd_render(root: Path, args: argparse.Namespace) -> int:
    principles = load_principles(root)
    agents = root / AGENTS_REL
    text = agents.read_text(encoding="utf-8")
    if args.write:
        updated = apply_index(text, render_index(principles))
        if updated != text:
            agents.write_text(updated, encoding="utf-8")
        print(f"wrote {AGENTS_REL}")
        return 0
    if args.check:
        return _report(index_drift(text, principles), f"OK {AGENTS_REL} principle index is current")
    print(render_index(principles))
    return 0


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path)


def _cmd_citations(root: Path, args: argparse.Namespace) -> int:
    if args.all and (args.session_log or args.transcript or args.phase):
        print("error: --all takes no session log, --phase or --transcript", file=sys.stderr)
        return 2
    if not args.all and args.session_log is None:
        print("error: give a session-log path or --all", file=sys.stderr)
        return 2
    logs = session_logs(root) if args.all else [args.session_log]
    known = principle_ids(root)
    problems: list[str] = []
    total = 0
    for log in logs:
        if not log.is_file():
            raise PrincipleError(f"session log not found: {log}")
        citations = parse_citations(log.read_text(encoding="utf-8"))
        if args.phase:
            citations = [c for c in citations if c.phase == args.phase]
        read = None
        if args.transcript is not None:
            if not args.transcript.is_file():
                raise PrincipleError(f"transcript not found: {args.transcript}")
            read = principles_read(args.transcript, {c.principle for c in citations})
        total += len(citations)
        problems.extend(citation_problems(citations, known, read, _rel(log, root)))
    status = _report(problems, f"OK {total} citations name existing principles")
    if status == 0 and args.transcript is None:
        print("NOTE read-in-session check not evaluated (no --transcript given)")
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate every principle file")
    render = sub.add_parser("render", help="print, check or write the AGENTS.md index")
    mode = render.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    cite = sub.add_parser("citations", help="validate principle citations in session logs")
    cite.add_argument("session_log", nargs="?", type=Path)
    cite.add_argument("--all", action="store_true", help="every openspec/changes/**/session-log.md")
    cite.add_argument("--phase", help="only this phase entry (name as in '## Phase: <name>')")
    cite.add_argument("--transcript", type=Path, help="session JSONL; enables the read check")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    handlers = {"check": _cmd_check, "render": _cmd_render, "citations": _cmd_citations}
    try:
        return handlers[args.command](root, args)
    except PrincipleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
