"""Outcome aggregation for /prototype-feature.

After the SKILL.md workflow has dispatched N variants, scored them via
``/validate-feature --phase smoke,spec``, and gathered the human pick-
and-choose feedback, the workflow calls into this module to:

  1. ``build_descriptor()`` — assemble a VariantDescriptor from those
     three inputs (plan + scoring + human picks).
  2. ``render_findings_markdown()`` — produce the markdown body with
     one section per variant plus an embedded JSON block per descriptor
     so /iterate-on-plan --prototype-context can parse it
     programmatically.
  3. ``write_findings_file()`` — persist the result as
     ``openspec/changes/<change-id>/prototype-findings.md``.

Spec scenarios:
  - PrototypeFindingsArtifact.findings-artifact-produced
  - PrototypeFindingsArtifact.human-pick-and-choose
  - VariantScoring.skeleton-fails-to-deploy (scoring failures are data,
    not exceptions)

Design decisions: D6 (existing validation phases for scoring),
D7 (pick-and-choose, not pick-one-winner), D9 (VariantDescriptor schema).

Arena discipline (apply-arena-discipline-to-prototype-feature, D4/D5/D6):
``build_arena_record()`` assembles the selection record (hidden rubric,
held-out results, optional judge verdict, the human pick with at most two
grafts, divergence) and ``write_findings_file(arena=...)`` writes it as a
``## Selection`` table plus a fenced JSON block beside the descriptors.
The winner always comes from the human pick; the judge is advisory.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

_PARALLEL_SCRIPTS = (
    Path(__file__).resolve().parents[2] / "parallel-infrastructure" / "scripts"
)
if str(_PARALLEL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_PARALLEL_SCRIPTS))

from variant_descriptor import (  # type: ignore[import-not-found]  # noqa: E402
    DEFAULT_DIVERGENCE_THRESHOLD,
    DIVERGENCE_METRIC,
    AutomatedScores,
    VariantDescriptor,
    validate_divergence_threshold,
    check_graft_cap,
    divergence_score,
)

FINDINGS_FILENAME = "prototype-findings.md"


def build_descriptor(
    *,
    variant_id: str,
    angle: str,
    vendor: str,
    change_id: str,
    scoring: dict[str, Any],
    human_picks: dict[str, bool],
    vendor_fallback: bool = False,
    synthesis_hint: str | None = None,
    model: str | None = None,
    held_out: Mapping[str, Any] | None = None,
) -> VariantDescriptor:
    """Build a VariantDescriptor from a variant's plan + scoring + picks.

    The branch is derived deterministically from ``change_id`` and
    ``variant_id`` — the SKILL workflow guarantees they match what
    ``worktree.py setup --branch-prefix prototype --agent-id v<n>``
    produced (see wp-worktree).
    """
    scores = AutomatedScores.from_dict(scoring)
    if held_out is not None:
        scores.held_out = {
            "passed": int(held_out["passed"]),
            "total": int(held_out["total"]),
            "failed": list(held_out.get("failed", [])),
        }
    return VariantDescriptor(
        variant_id=variant_id,
        angle=angle,
        vendor=vendor,
        branch=f"prototype/{change_id}/{variant_id}",
        automated_scores=scores,
        human_picks=dict(human_picks),
        vendor_fallback=vendor_fallback,
        synthesis_hint=synthesis_hint,
        model=model,
    )


# --- Arena record (D4/D5/D6) -----------------------------------------------

GitRunner = Callable[[Sequence[str]], str]


def _default_git(argv: Sequence[str]) -> str:
    return subprocess.run(  # noqa: S603 - argv list, no shell
        list(argv), capture_output=True, text=True, check=True
    ).stdout


def changed_paths(branch: str, base: str, runner: GitRunner | None = None) -> list[str]:
    """Paths a variant branch changed: ``git diff --name-only base...branch``."""
    out = (runner or _default_git)(["git", "diff", "--name-only", f"{base}...{branch}"])
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def build_arena_record(
    *,
    descriptors: Sequence[VariantDescriptor],
    human_pick: Mapping[str, Any],
    changed_paths_by_variant: Mapping[str, Sequence[str]],
    held_out: Mapping[str, Any] | None = None,
    judge: Mapping[str, Any] | None = None,
    divergence_threshold: float = DEFAULT_DIVERGENCE_THRESHOLD,
) -> dict[str, Any]:
    """Assemble the arena record that sits beside the descriptors.

    Fails before anything is written when:
      - the pick was not made by a human (``picked_by`` must be ``"human"``);
      - the effective grafts exceed the cap (``GraftLimitExceeded``), counting
        non-winner aspect picks as grafts exactly as convergence does.

    The winner is copied from the human pick only; a judge recommendation is
    recorded beside it and never replaces it. ``grafts`` holds the full
    effective list (aspect grafts plus named parts).
    """
    if not isinstance(human_pick, Mapping) or human_pick.get("picked_by") != "human":
        raise ValueError(
            "arena record needs a human pick (picked_by='human') before any judge "
            "verdict is recorded; the pick stays human"
        )
    winner = human_pick.get("winner")
    grafts = check_graft_cap(list(descriptors), winner, list(human_pick.get("grafts") or []))
    threshold = validate_divergence_threshold(divergence_threshold)
    paths = {vid: sorted(set(ps)) for vid, ps in sorted(changed_paths_by_variant.items())}
    return {
        "record": "arena",
        "rubric": {"visibility": "hidden"},
        "held_out": dict(held_out) if held_out is not None else None,
        "judge": dict(judge) if judge is not None else {"status": "disabled"},
        "human_pick": {"winner": winner, "grafts": grafts, "picked_by": "human"},
        "divergence": {
            "metric": DIVERGENCE_METRIC,
            "threshold": threshold,
            "score": divergence_score(paths),
            "changed_paths": paths,
        },
    }


def _render_selection_section(arena: Mapping[str, Any]) -> str:
    pick = arena["human_pick"]
    judge = arena.get("judge") or {"status": "disabled"}
    grafts = ", ".join(f"{g['variant_id']}:{g['part']}" for g in pick["grafts"]) or "(none)"
    status = judge.get("status", "disabled")
    if status == "recorded":
        judge_cell = f"{judge.get('recommendation')}"
        if judge.get("rationale"):
            judge_cell += f": {judge['rationale']}"
        who = ", ".join(str(judge[k]) for k in ("vendor", "family", "tier") if judge.get(k))
        if who:
            judge_cell += f" ({who})"
    elif status == "disabled":
        judge_cell = "(judge not enabled)"
    else:
        judge_cell = f"({status}: {judge.get('reason') or 'no reason given'})"
    div = arena["divergence"]
    score = "n/a" if div.get("score") is None else f"{div['score']}"
    reframe = div.get("score") is not None and div["score"] > div["threshold"]
    lines = [
        "## Selection",
        "",
        "| Human pick (decides) | Judge recommendation (advisory) |",
        "|---|---|",
        f"| {pick['winner']} (grafts: {grafts}) | {judge_cell} |",
        "",
        f"- **Divergence**: {score} (threshold {div['threshold']})"
        + (" — reframe recommended" if reframe else ""),
    ]
    held = arena.get("held_out")
    if held:
        per = ", ".join(
            f"{vid} {r['passed']}/{r['total']}" for vid, r in sorted(held["results"].items())
        )
        lines.append(f"- **Held-out checks** (scored after all variants finished): {per}")
    lines.extend(["", "```json", json.dumps(dict(arena), indent=2), "```", ""])
    return "\n".join(lines)


def _render_variant_section(d: VariantDescriptor) -> str:
    """One ``## Variant <id>`` block.

    Embeds the structured payload as a fenced JSON block so
    /iterate-on-plan --prototype-context can ``json.loads`` it without
    fragile markdown parsing.
    """
    smoke_status = "✓ pass" if d.automated_scores.smoke_pass else "✗ fail"
    picked = sorted(k for k, v in d.human_picks.items() if v)
    picked_text = ", ".join(picked) if picked else "(none)"

    payload = json.dumps(d.to_dict(), indent=2)

    lines = [
        f"## Variant {d.variant_id}",
        "",
        f"- **Angle**: {d.angle}",
        f"- **Vendor**: {d.vendor}"
        + (" (fallback)" if d.vendor_fallback else ""),
        f"- **Branch**: `{d.branch}`",
        f"- **Smoke**: {smoke_status}",
        f"- **Spec coverage**: "
        f"{d.automated_scores.spec_covered}/{d.automated_scores.spec_total}",
        f"- **Human picks**: {picked_text}",
    ]
    if d.synthesis_hint:
        lines.append(f"- **Hint**: {d.synthesis_hint}")
    lines.extend(["", "```json", payload, "```", ""])
    return "\n".join(lines)


def render_findings_markdown(
    *,
    change_id: str,
    descriptors: list[VariantDescriptor],
    arena: Mapping[str, Any] | None = None,
) -> str:
    """Render the full prototype-findings.md body."""
    head = [
        f"# Prototype Findings — {change_id}",
        "",
        "Generated by `/prototype-feature`. Each variant section embeds a",
        "JSON block conforming to ``contracts/schemas/variant-descriptor.schema.json``",
        "for machine consumption by `/iterate-on-plan --prototype-context`.",
        "",
    ]
    sections = [_render_variant_section(d) for d in descriptors]
    if arena is not None:
        sections.append(_render_selection_section(arena))
    return "\n".join(head + sections)


def write_findings_file(
    *,
    change_dir: Path,
    descriptors: list[VariantDescriptor],
    arena: Mapping[str, Any] | None = None,
) -> Path:
    """Persist the rendered findings to ``<change_dir>/prototype-findings.md``.

    With ``arena``, the graft cap and the human-pick rule are re-checked
    before anything is written, so an excess selection never reaches disk.
    """
    if not descriptors:
        raise ValueError("Cannot write findings file from empty descriptor list")
    if arena is not None:
        pick = arena.get("human_pick") or {}
        if pick.get("picked_by") != "human":
            raise ValueError("arena record's pick must be made by a human")
        check_graft_cap(list(descriptors), pick.get("winner"), list(pick.get("grafts") or []))
    change_dir.mkdir(parents=True, exist_ok=True)
    body = render_findings_markdown(
        change_id=change_dir.name, descriptors=descriptors, arena=arena
    )
    out = change_dir / FINDINGS_FILENAME
    out.write_text(body)
    return out


__all__ = [
    "FINDINGS_FILENAME",
    "build_arena_record",
    "build_descriptor",
    "changed_paths",
    "render_findings_markdown",
    "write_findings_file",
]
