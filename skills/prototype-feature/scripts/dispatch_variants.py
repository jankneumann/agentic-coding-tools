"""Variant planning + vendor diversity policy for /prototype-feature.

Pure-function helpers that the SKILL.md workflow calls before dispatching
Task() agents. Keeping the planning surface unit-testable means we can
TDD the variant-count, angle-count, and vendor-diversity rules without
having to actually run parallel agents.

The actual Task() dispatch — creating worktrees per variant, sending
each agent its angle prompt, waiting for completion — happens in the
SKILL.md workflow steps. This module's job is to (a) refuse invalid
inputs early and (b) hand the SKILL a ready-to-execute plan.

Spec scenarios:
  - PrototypeFeatureSkill.default-variant-dispatch
  - PrototypeFeatureSkill.custom-variant-count-and-angles
  - PrototypeFeatureSkill.variant-count-out-of-bounds
  - VendorDiversityPolicy.sufficient / insufficient / recorded

Design decisions: D2 (default 3 variants), D3 (best-effort vendor
diversity with single-vendor fallback), D5 (angle prompts).

Hidden rubric (apply-arena-discipline-to-prototype-feature, D1): the
variant prompt is rendered here, never inline in SKILL.md, and the
renderer refuses any prompt that tells a variant how it will be judged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

# Bounds from D2 / spec. Kept as module constants so tests can assert
# against them directly — accidental changes to these break the spec contract.
MIN_VARIANTS: Final[int] = 2
MAX_VARIANTS: Final[int] = 6

# Default angles from D5. Tuple to make the default immutable; tests
# assert exact equality so any reordering shows up in CI.
DEFAULT_ANGLES: Final[tuple[str, str, str]] = (
    "simplest",
    "extensible",
    "pragmatic",
)


class VariantPlanError(ValueError):
    """Raised when the requested plan can't be satisfied (bad bounds,
    angle-count mismatch, no vendors)."""


@dataclass(frozen=True)
class VariantSpec:
    """Per-variant invocation parameters the SKILL workflow consumes."""

    variant_id: str
    angle: str
    branch: str
    worktree_relpath: str


@dataclass
class VariantPlan:
    """All N variant specs plus their shared change-id."""

    change_id: str
    variants: list[VariantSpec] = field(default_factory=list)


@dataclass
class VendorAssignment:
    """Result of resolve_vendor_assignment.

    ``per_variant`` is variant_id → vendor_name. ``fallback`` is True
    when fewer distinct vendors were available than variants requested
    (so all variants ended up on the most-available vendor per D3).
    """

    per_variant: dict[str, str]
    fallback: bool


def plan_variants(
    change_id: str,
    variants: int = 3,
    angles: list[str] | None = None,
) -> VariantPlan:
    """Validate inputs and emit a ready-to-dispatch VariantPlan.

    Rules (D2 / D5 / spec):
      - 2 ≤ variants ≤ 6 (else VariantPlanError)
      - angle count == variants (else VariantPlanError); when omitted,
        default angles are used ONLY if variants == 3, otherwise the
        caller must supply angles to avoid silent guessing.
    """
    if variants < MIN_VARIANTS or variants > MAX_VARIANTS:
        raise VariantPlanError(
            f"variants={variants} outside allowed range "
            f"{MIN_VARIANTS}-{MAX_VARIANTS}."
        )

    if angles is None:
        if variants != len(DEFAULT_ANGLES):
            raise VariantPlanError(
                f"variants={variants} but no --angles supplied; "
                f"default angles only cover {len(DEFAULT_ANGLES)} variants."
            )
        angles = list(DEFAULT_ANGLES)
    elif len(angles) != variants:
        raise VariantPlanError(
            f"--angles count ({len(angles)}) must equal "
            f"--variants ({variants})."
        )

    specs = [
        VariantSpec(
            variant_id=f"v{n}",
            angle=angles[n - 1],
            branch=f"prototype/{change_id}/v{n}",
            worktree_relpath=f".git-worktrees/{change_id}/v{n}",
        )
        for n in range(1, variants + 1)
    ]
    return VariantPlan(change_id=change_id, variants=specs)


def resolve_vendor_assignment(
    plan: VariantPlan,
    available_vendors: list[str],
) -> VendorAssignment:
    """Per D3: best-effort distinct vendor per variant; fall back to
    one-vendor-for-all when fewer distinct vendors than variants.

    Never raises on insufficient vendors — only on zero (truly unrunnable).
    """
    if not available_vendors:
        raise VariantPlanError(
            "No vendors available; cannot dispatch any variants."
        )

    n = len(plan.variants)
    distinct_count = len(set(available_vendors))

    if distinct_count >= n:
        # One distinct vendor per variant. Preserve the caller's order
        # so the assignment is deterministic.
        seen: set[str] = set()
        ordered_distinct: list[str] = []
        for v in available_vendors:
            if v not in seen:
                ordered_distinct.append(v)
                seen.add(v)
        per_variant = {
            spec.variant_id: ordered_distinct[i]
            for i, spec in enumerate(plan.variants)
        }
        return VendorAssignment(per_variant=per_variant, fallback=False)

    # Fallback path: all variants share the most-available vendor.
    # "Most-available" = first in the available_vendors list, which the
    # caller is expected to sort by health (vendor_health.HealthReport).
    fallback_vendor = available_vendors[0]
    per_variant = {spec.variant_id: fallback_vendor for spec in plan.variants}
    return VendorAssignment(per_variant=per_variant, fallback=True)


# --- Hidden rubric (arena discipline D1) -----------------------------------

# Case-insensitive patterns a variant prompt must never contain. They name
# how variants are judged: the validation phases, scores, the held-out
# check set, the judge, or the rubric itself. A bare "spec" stays allowed
# because ``specs/`` is legitimate context for every variant.
RUBRIC_PATTERNS: Final[tuple[str, ...]] = (
    r"validate-feature",
    r"--phase",
    r"\bsmoke\b",
    r"\bscor(?:e|es|ed|ing)\b",
    r"held[- ]?out",
    r"check[- ]set",
    r"rubric",
    r"\bjudge",
    r"spec[- ]coverage",
    r"evaluat(?:e|ed|ion|or)",
)
_RUBRIC_RE: Final[re.Pattern[str]] = re.compile(
    "|".join(f"(?:{p})" for p in RUBRIC_PATTERNS), re.IGNORECASE
)


class RubricLeak(ValueError):
    """Raised when a variant prompt names how variants are judged."""

    def __init__(self, term: str) -> None:
        super().__init__(
            f"variant prompt names the scoring rubric (matched {term!r}); "
            "variants must not be told how they are judged"
        )
        self.term = term


def assert_prompt_hides_rubric(text: str) -> None:
    """Raise :class:`RubricLeak` naming the first rubric term in ``text``."""
    match = _RUBRIC_RE.search(text)
    if match:
        raise RubricLeak(match.group(0))


def render_variant_prompt(
    spec: VariantSpec,
    change_id: str,
    angle_prompt: str,
    variation: str | None = None,
) -> str:
    """Render the full Task() prompt for one variant, rubric hidden.

    The prompt states the angle, the context (proposal artifacts, worktree,
    branch), the goal and the constraints. It never says how the skeleton
    will be judged. The guard runs on the instruction text: the template
    prose, the angle, operator angle text and ``variation`` (the
    single-vendor style nudge from D3); a leak raises before anything is
    dispatched. Structural identifiers (change id, worktree, branch) are
    left out of the scan: they name the work, not how it is judged, and a
    legitimate change id such as ``add-score-tracking`` must still render.
    """
    if not angle_prompt or not angle_prompt.strip():
        raise VariantPlanError(f"variant {spec.variant_id}: angle prompt is blank")
    style = f"\n## Style\n{variation.strip()}\n" if variation and variation.strip() else ""
    instructions = _prompt_template(
        spec, "<change-id>", "<worktree>", "<branch>", angle_prompt.strip(), style
    )
    assert_prompt_hides_rubric(instructions)
    return _prompt_template(
        spec, change_id, spec.worktree_relpath, spec.branch, angle_prompt.strip(), style
    )


def _prompt_template(
    spec: VariantSpec,
    change_id: str,
    worktree: str,
    branch: str,
    angle_prompt: str,
    style: str,
) -> str:
    return f"""You are variant {spec.variant_id} for OpenSpec change {change_id}.

## Angle (your design value: {spec.angle})
{angle_prompt}
{style}
## Context
- proposal.md, design.md, specs/, tasks.md from the approved proposal
- worktree: {worktree}
- branch: {branch}  (you commit here; never touch other branches)

## Goal
Produce a *working skeleton* that demonstrates how your angle would
shape the implementation. Skeletons need not be feature-complete; they
must build and start with the project's ordinary commands.

## Constraints
- Do not modify openspec/changes/{change_id}/ (the proposal is fixed).
- Commit incrementally with conventional messages.
- Stop after producing the skeleton; do NOT iterate on test failures
  unless the failure is a syntactic mistake in your own code.
"""


__all__ = [
    "DEFAULT_ANGLES",
    "MAX_VARIANTS",
    "MIN_VARIANTS",
    "RUBRIC_PATTERNS",
    "RubricLeak",
    "VariantPlan",
    "VariantPlanError",
    "VariantSpec",
    "VendorAssignment",
    "assert_prompt_hides_rubric",
    "plan_variants",
    "render_variant_prompt",
    "resolve_vendor_assignment",
]
