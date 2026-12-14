#!/usr/bin/env python3
"""Audit driver for the audit-choices skill.

Ties together `collect_evidence.py` (evidence bundle + session-log
cross-reference resolver) and `choices_ledger.py` (stable_id, schema
validation, idempotent ledger writer, choices.md renderer).

The auditor sub-agent itself is dispatched by the orchestrating Claude
Code agent per SKILL.md — never from this module. This module only
validates and persists the candidate entries the sub-agent already
returned (D7): it drops entries whose provenance cites a commit or file
absent from the audited range, resolves each surviving candidate's
self-reported cross-reference deterministically against session-log.md,
computes each entry's content-derived stable_id, and writes the ledger
pair. No LLM SDK import anywhere in this file (host-assisted invariant).

D6 — non-blocking by construction: `run_audit()` never raises; any
internal error (missing repo, unreadable schema, git failure, ...) is
caught and reported via `AuditRunResult.ok = False` /
`AuditRunResult.error` instead. `_cli()` always returns 0 regardless of
`run_audit()`'s outcome or of the verdicts the ledger records.

Cross-family independence (audit-decision-trails-cross-model-against-the-
transcript): before anything is read or written, the auditor's identity is
compared with the author's through ``shared.model_independence``. A
same-family audit is *refused* (``refused=True``, nothing written) unless it
is declared as an inline fallback with a ``degraded_reason``, in which case
it is written with ``independence: degraded``. An audit whose families cannot
be determined is written as ``independence: unverified`` with the reason.
Neither case is ever recorded as an independent audit.

Transcript comparison: given a session transcript, decisions stated in it
but missing from the session-log trail (and the reverse) are recorded as
``trail_findings``. Candidate ``evidence`` pointers that are free text or do
not resolve drop their entry, like hallucinated provenance does.
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))
sys.path.insert(0, str(_THIS_DIR.parents[1]))  # .../skills, for shared.artifact_paths

import choices_ledger  # noqa: E402
import choices_paths  # noqa: E402
import collect_evidence  # noqa: E402
import transcript_trail  # noqa: E402
from shared.artifact_paths import DEFAULT_RETAIN, apply_retention  # noqa: E402
from shared.model_independence import (  # noqa: E402
    archetype_tier,
    check_independence,
    model_family,
    resolve_tier_identity,
    vendor_for_harness,
)

logger = logging.getLogger(__name__)


@dataclass
class AuditRunResult:
    """Outcome of one `run_audit()` call. `ok=False` never raises to the
    caller — it is the D6 "never blocks" signal for internal errors."""

    ok: bool
    change_id: str
    json_path: Path | None = None
    md_path: Path | None = None
    kept_count: int = 0
    dropped_count: int = 0
    dropped: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    # True when the audit was refused for lack of independence: nothing was
    # written. Distinct from an internal error, which also has ok=False.
    refused: bool = False
    independence: str | None = None
    trail_findings: list[dict[str, Any]] = field(default_factory=list)


_AUDITOR_KEYS = (
    "vendor", "archetype", "dispatch_mode", "model", "tier", "family",
    "author_vendor", "author_model", "author_family", "independence", "degraded_reason",
)


def assess_auditor(
    auditor: dict[str, Any] | None,
    author: dict[str, Any] | None,
    *,
    archetypes_path: Path | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Return ``(auditor_record, refusal_reason)`` for one audit.

    The record is what the ledger's ``auditor`` object stores. A missing
    auditor model is resolved from the archetypes.yaml tier of the auditor's
    archetype for its vendor, so the reviewer model shown in the ledger always
    comes from the roster, never from a constant. ``refusal_reason`` is set
    only when the audit must not be written at all.
    """
    given = {k: v for k, v in (auditor or {}).items() if k in _AUDITOR_KEYS and v}
    record: dict[str, Any] = {k: given[k] for k in ("vendor", "archetype", "dispatch_mode") if k in given}
    if given.get("vendor"):
        tier = given.get("tier") or (
            archetype_tier(given["archetype"], path=archetypes_path) if given.get("archetype") else None
        )
        model = given.get("model")
        if tier and not model:
            model = resolve_tier_identity(given["vendor"], tier, path=archetypes_path)["model"]
        if model:
            record["model"] = model
        if tier:
            record["tier"] = tier
    family = model_family(vendor=record.get("vendor"), model=record.get("model"))
    if family:
        record["family"] = family

    author = {k: v for k, v in (author or {}).items() if v}
    if author.get("vendor"):
        record["author_vendor"] = author["vendor"]
    if author.get("model"):
        record["author_model"] = author["model"]
    author_family = model_family(vendor=author.get("vendor"), model=author.get("model"))
    if author_family:
        record["author_family"] = author_family

    supplied_reason = given.get("degraded_reason")
    if not given.get("vendor") and not given.get("model"):
        record["independence"] = "unverified"
        record["degraded_reason"] = supplied_reason or "auditor identity not supplied"
        return record, None

    verdict = check_independence(
        [author] if author else [], {"vendor": record.get("vendor"), "model": record.get("model")}
    )
    if verdict.status == "independent":
        record["independence"] = "cross-family"
        if supplied_reason:
            record["degraded_reason"] = supplied_reason
        return record, None
    if verdict.status == "same_family":
        if record.get("dispatch_mode") == "inline-fallback" and supplied_reason:
            record["independence"] = "degraded"
            record["degraded_reason"] = supplied_reason
            return record, None
        return record, (
            f"audit refused: auditor is not independent of the author ({verdict.reason}); "
            "dispatch a cross-family auditor, or record an inline-fallback with a "
            "degraded reason"
        )
    record["independence"] = "unverified"
    record["degraded_reason"] = supplied_reason or verdict.reason
    return record, None


def _file_line_counts(
    repo_root: Path, head_sha: str, candidates: list[dict[str, Any]]
) -> dict[str, int]:
    """Line counts at *head_sha* for every file a candidate's evidence cites."""
    paths: set[str] = set()
    for candidate in candidates:
        evidence = candidate.get("evidence")
        if not isinstance(evidence, list):
            continue
        for pointer in evidence:
            match = choices_ledger.EVIDENCE_POINTER.match(pointer) if isinstance(pointer, str) else None
            if match and match.group("path"):
                paths.add(match.group("path"))
    counts: dict[str, int] = {}
    for path in sorted(paths):
        shown = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{head_sha}:{path}"],
            capture_output=True,
            text=True,
        )
        if shown.returncode == 0:
            counts[path] = len(shown.stdout.splitlines())
    return counts


def _head_sha(repo_root: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def run_audit(
    *,
    repo_root: Path,
    change_id: str,
    base_sha: str,
    head_sha: str,
    candidates: list[dict[str, Any]],
    run_id: str,
    auditor: dict[str, Any] | None = None,
    now: datetime | None = None,
    git_sha: str | None = None,
    author: dict[str, Any] | None = None,
    transcript_path: Path | str | None = None,
    transcript_harness: str | None = None,
    transcript_session: str | None = None,
    transcript_base_dir: str | None = None,
    archetypes_path: Path | None = None,
) -> AuditRunResult:
    """Validate candidate entries from the auditor sub-agent and persist
    the ledger pair.

    *auditor* is ``{vendor, model?, archetype?, tier?, dispatch_mode?,
    degraded_reason?}`` and *author* is ``{vendor, model?}``. When *author*
    is not given it is inferred from the transcript's harness and model.
    A same-family audit returns ``refused=True`` and writes nothing (see
    the module docstring).

    Never raises: any internal failure is caught and reported in the
    returned result with `ok=False` (D6 — the audit never blocks, even on
    internal error). Adverse verdicts (`unsound`, `needs-user`) are
    ordinary, successful outcomes — `ok=True` regardless of what the
    entries' verdicts are.
    """
    try:
        return _run_audit_inner(
            repo_root=repo_root,
            change_id=change_id,
            base_sha=base_sha,
            head_sha=head_sha,
            candidates=candidates,
            run_id=run_id,
            auditor=auditor,
            now=now,
            git_sha=git_sha,
            author=author,
            transcript_path=transcript_path,
            transcript_harness=transcript_harness,
            transcript_session=transcript_session,
            transcript_base_dir=transcript_base_dir,
            archetypes_path=archetypes_path,
        )
    except Exception as exc:  # noqa: BLE001 - D6: the audit never blocks
        logger.warning("audit-choices: internal error, ledger not updated: %s", exc)
        return AuditRunResult(ok=False, change_id=change_id, error=str(exc))


def _resolve_entry(
    candidate: dict[str, Any], known_decisions: list[dict[str, str]]
) -> dict[str, Any]:
    """Fill in the fields the script — not the sub-agent — is responsible
    for: the self-reported cross-reference (D5) and the content-derived
    stable_id (D3). Any self_reported/session_log_ref the candidate
    already carried is replaced, since only the deterministic resolver's
    answer is trustworthy provenance for those two fields."""
    entry = dict(candidate)
    self_reported, ref = collect_evidence.resolve_self_reported(
        entry.get("choice", ""), known_decisions
    )
    entry["self_reported"] = self_reported
    if self_reported and ref:
        entry["session_log_ref"] = ref
    else:
        entry.pop("session_log_ref", None)

    provenance = entry.get("provenance") or {}
    entry["stable_id"] = choices_ledger.compute_stable_id(
        choice=entry.get("choice", ""),
        files=provenance.get("files", []),
        gap=entry.get("gap", ""),
    )
    return entry


def _run_audit_inner(
    *,
    repo_root: Path,
    change_id: str,
    base_sha: str,
    head_sha: str,
    candidates: list[dict[str, Any]],
    run_id: str,
    auditor: dict[str, Any] | None,
    now: datetime | None,
    git_sha: str | None,
    author: dict[str, Any] | None,
    transcript_path: Path | str | None,
    transcript_harness: str | None,
    transcript_session: str | None,
    transcript_base_dir: str | None,
    archetypes_path: Path | None,
) -> AuditRunResult:
    try:
        transcript = transcript_trail.load_from_args(
            path=transcript_path,
            harness=transcript_harness,
            session_id=transcript_session,
            base_dir=transcript_base_dir,
        )
    except transcript_trail.TranscriptError as exc:
        # A comparison that was asked for and could not run is an error, not
        # a silent "no transcript": nothing is written.
        return AuditRunResult(ok=False, change_id=change_id, error=f"transcript: {exc}")

    # An identity with only empty values (the CLI's no-flags record) is truthy
    # but names no one; drop it so the transcript can still supply the author.
    author = {k: v for k, v in (author or {}).items() if v} or None
    if not author and transcript is not None:
        inferred = {
            "vendor": vendor_for_harness(transcript.harness),
            "model": transcript.model,
        }
        author = {k: v for k, v in inferred.items() if v} or None

    # Independence first: a refused audit must not read or write anything.
    auditor_record, refusal = assess_auditor(auditor, author, archetypes_path=archetypes_path)
    if refusal:
        logger.warning("audit-choices: %s", refusal)
        return AuditRunResult(
            ok=False,
            change_id=change_id,
            error=refusal,
            refused=True,
            independence="refused",
        )

    bundle = collect_evidence.collect_evidence(
        repo_root,
        change_id=change_id,
        base_sha=base_sha,
        head_sha=head_sha,
        transcript=transcript,
    )

    # D7 hallucination guard: drop anything citing a commit/file outside
    # the audited range before it gets anywhere near persistence.
    kept_provenance, dropped_provenance = choices_ledger.filter_valid_provenance(
        candidates, known_commits=bundle.known_commits, known_files=bundle.known_files
    )

    # Evidence pointers: free text, or a pointer that does not resolve to a
    # commit in the range, a file line at head, or an event in the supplied
    # transcript, drops the entry.
    resolver = choices_ledger.EvidenceResolver(
        known_commits=bundle.known_commits,
        file_line_counts=_file_line_counts(repo_root, head_sha, kept_provenance),
        transcript_event_ids=bundle.transcript_event_ids,
    )
    kept_provenance, dropped_evidence = choices_ledger.filter_resolvable_evidence(
        kept_provenance, resolver
    )
    dropped_provenance = dropped_provenance + dropped_evidence

    trail_findings = (
        transcript_trail.compare_trail(transcript, bundle.known_decisions)
        if transcript is not None
        else None
    )

    resolved = [_resolve_entry(candidate, bundle.known_decisions) for candidate in kept_provenance]

    # Second validation pass: entries missing a required field or carrying
    # a bad enum value are dropped too, not persisted half-formed.
    valid_entries, invalid_entries = choices_ledger.split_schema_valid(resolved)
    dropped_all = dropped_provenance + invalid_entries

    # Resolved here, not before `collect_evidence` above: on `main` these two
    # are captured immediately before the header is built, and the change-id
    # form is contracted byte-for-byte unchanged. Hoisting them earlier makes
    # a slow evidence pass or a moving HEAD produce a different
    # `generated_at`/`git_sha` than it would have.
    resolved_now = now or datetime.now(timezone.utc)
    resolved_git_sha = git_sha or _head_sha(repo_root)

    # D5: a `range:`-prefixed recorded id routes to a dated run directory
    # under openspec/choices/ (D1); everything else keeps writing to
    # openspec/changes/<change-id>/, byte-for-byte as before.
    # collect_evidence.py derives its own openspec/changes/<change_id> path
    # for reading only (D5) and is deliberately left alone.
    #
    # For the range form this call RESERVES the directory by creating it
    # (D8), so it is made as late as possible: everything that can fail —
    # evidence collection, provenance filtering, schema validation — has
    # already run. What can still fail is the pair write itself, so an empty
    # reserved directory is cleaned up below rather than left behind for
    # `list_active_runs` to count as a run that produced no ledger.
    change_dir = choices_paths.route_output_dir(
        repo_root=repo_root, change_id=change_id, now=resolved_now, git_sha=resolved_git_sha
    )

    header = choices_ledger.make_header(now=resolved_now, git_sha=resolved_git_sha, run_id=run_id)

    try:
        json_path, md_path = choices_ledger.write_ledger_pair(
            change_dir,
            header=header,
            change_id=change_id,
            audited_range={"base_sha": base_sha, "head_sha": head_sha},
            entries=valid_entries,
            auditor=auditor_record,
            transcript=bundle.transcript_info,
            trail_findings=trail_findings,
        )
    except Exception:
        # D6: a reserved-but-empty run directory is a fourth effect outside
        # the closed write set, and `list_active_runs` would count it. Only
        # remove it when it is genuinely empty — never delete a written pair.
        if choices_paths.is_range_change_id(change_id):
            try:
                change_dir.rmdir()
            except OSError:
                pass
        raise

    # D6: a range run's only other effects are the latest.* copies at
    # openspec/choices/ (this block) and retention's archive move, which
    # runs after and can never turn this successful write into a failure.
    if choices_paths.is_range_change_id(change_id):
        choices_root = choices_paths.choices_root_for(repo_root)
        paths = choices_paths.build_choices_paths(choices_root, change_dir.name)
        # Guarded for the same reason retention is (D8): the pair is already
        # on disk at this point, so letting a copy failure reach the outer
        # handler would report ok=False with json_path=None for a run whose
        # ledger was in fact persisted. The workflow would then skip
        # committing a ledger that exists. latest.* is a convenience pointer,
        # not the artifact.
        try:
            shutil.copyfile(json_path, paths.latest_json)
            shutil.copyfile(md_path, paths.latest_md)
        except OSError as exc:
            logger.warning(
                "audit-choices: could not update the latest.* pointers at %s; "
                "the run's ledger pair is written and valid: %s",
                choices_root,
                exc,
            )

        # D8: retention runs last and can never turn this successful write
        # into a failure — a housekeeping failure is not a write failure.
        try:
            apply_retention(choices_root, retain=DEFAULT_RETAIN, protect=change_dir.name)
        except Exception as exc:  # noqa: BLE001 - D8: retention never fails a successful run
            logger.warning(
                "audit-choices: retention failed for the standalone-audit "
                "directory %s; the standalone-audit tree may exceed its "
                "retention bound until this is resolved: %s",
                choices_root,
                exc,
            )

    return AuditRunResult(
        ok=True,
        change_id=change_id,
        json_path=json_path,
        md_path=md_path,
        kept_count=len(valid_entries),
        dropped_count=len(dropped_all),
        dropped=dropped_all,
        independence=auditor_record.get("independence"),
        trail_findings=list(trail_findings or []),
    )


def _cli() -> int:
    """CLI wrapper: reads candidate entries JSON, writes the ledger pair.
    D6: always returns 0, printing a warning to stderr on internal error
    (never on adverse verdicts, which are a normal, successful outcome)."""
    import argparse

    p = argparse.ArgumentParser(description="audit-choices ledger driver")
    p.add_argument("--change-id", required=True)
    p.add_argument("--base-sha", required=True)
    p.add_argument("--head-sha", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument(
        "--candidates", default="-", help="candidate entries JSON array (default: stdin)"
    )
    p.add_argument("--repo-root", default=".")
    p.add_argument("--author-vendor", help="vendor lane that authored the change")
    p.add_argument("--author-model", help="model the author ran on, if known")
    p.add_argument("--auditor-vendor", help="vendor lane the auditor ran on")
    p.add_argument("--auditor-model", help="auditor model (default: resolved from its tier)")
    p.add_argument("--auditor-archetype", default=None, help="archetypes.yaml archetype")
    p.add_argument("--auditor-tier", default=None, help="archetypes.yaml tier override")
    p.add_argument(
        "--dispatch-mode", choices=["subagent", "provider-neutral", "inline-fallback"]
    )
    p.add_argument("--degraded-reason", help="why the auditor could not be cross-family")
    p.add_argument("--transcript", help="normalized-event JSONL to compare the trail against")
    p.add_argument("--transcript-harness", help="raw harness name (collect-transcripts adapter)")
    p.add_argument("--transcript-session", help="session id for --transcript-harness")
    p.add_argument("--transcript-base-dir", help="adapter base directory override")
    args = p.parse_args()

    try:
        if args.candidates == "-":
            candidates = json.load(sys.stdin)
        else:
            candidates = json.loads(Path(args.candidates).read_text())
    except Exception as exc:  # noqa: BLE001 - D6: never blocks, even on bad input
        print(f"audit-choices: WARNING - could not read candidates: {exc}", file=sys.stderr)
        return 0

    result = run_audit(
        repo_root=Path(args.repo_root).resolve(),
        change_id=args.change_id,
        base_sha=args.base_sha,
        head_sha=args.head_sha,
        candidates=candidates,
        run_id=args.run_id,
        auditor={
            "vendor": args.auditor_vendor,
            "model": args.auditor_model,
            "archetype": args.auditor_archetype,
            "tier": args.auditor_tier,
            "dispatch_mode": args.dispatch_mode,
            "degraded_reason": args.degraded_reason,
        },
        author={"vendor": args.author_vendor, "model": args.author_model},
        transcript_path=args.transcript,
        transcript_harness=args.transcript_harness,
        transcript_session=args.transcript_session,
        transcript_base_dir=args.transcript_base_dir,
    )
    if result.ok:
        print(
            f"audit-choices: wrote {result.json_path} "
            f"({result.kept_count} entries, {result.dropped_count} dropped, "
            f"independence {result.independence}, "
            f"{len(result.trail_findings)} trail findings)"
        )
    else:
        print(f"audit-choices: WARNING - {result.error}", file=sys.stderr)
    return 0  # D6: never blocks


if __name__ == "__main__":
    raise SystemExit(_cli())
