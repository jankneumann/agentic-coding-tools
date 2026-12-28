"""VariantDescriptor + synthesize_variants — the parallel-infrastructure
half of the prototyping stage (D9, D7).

A ``VariantDescriptor`` is the in-memory representation of one row in
``prototype-findings.md`` — a single variant skeleton's record after the
prototype-feature skill has dispatched, scored, and human-reviewed it.

``synthesize_variants(descriptors, change_id)`` collapses N descriptors
into a single ``synthesis_plan`` dict that ``/iterate-on-plan
--prototype-context`` consumes during convergence-aware refinement.
The plan enumerates per-aspect source-variant picks and surfaces
multi-pick situations as ``convergence.merge-*`` recommended findings
rather than silently collapsing them — D7's "best design is synthesis,
not winners" principle.

With an arena record (``arena=``), synthesis also enforces the arena
disciplines: the human-picked winner is the base, at most ``MAX_GRAFTS``
parts may be taken from non-winning variants (``GraftLimitExceeded``
otherwise), and divergence past the threshold emits a
``convergence.reframe`` finding.

The dict shapes here mirror ``contracts/schemas/variant-descriptor.schema.json``
and ``contracts/schemas/synthesis-plan.schema.json``. Round-trip tests
in ``skills/tests/parallel-infrastructure/`` validate against the
published schemas to catch drift.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Final, Literal

ASPECTS: Final[tuple[str, str, str, str]] = ("data_model", "api", "tests", "layout")
AspectName = Literal["data_model", "api", "tests", "layout"]

_VARIANT_ID_RE = re.compile(r"^v[1-9][0-9]*$")
_BRANCH_RE = re.compile(r"^prototype/.+/v[1-9][0-9]*$")

# Arena limits. Grafts are parts taken from non-winning variants; the
# convergence step refuses a selection with more than MAX_GRAFTS of them.
MAX_GRAFTS: Final[int] = 2
DEFAULT_DIVERGENCE_THRESHOLD: Final[float] = 0.7
DIVERGENCE_METRIC: Final[str] = "mean-pairwise-jaccard"


class GraftLimitExceeded(ValueError):
    """Raised when a selection takes more than MAX_GRAFTS parts from
    non-winning variants. Convergence fails closed: no plan is returned."""


@dataclass
class AutomatedScores:
    """Smoke + spec-coverage scores for one variant skeleton.

    Mirrors the ``automated_scores`` sub-object in the schema. Optional
    free-form fields (smoke.report, spec.missing) are kept as plain
    members so to_dict() round-trips cleanly.
    """

    smoke_pass: bool
    smoke_report: str | None = None
    spec_covered: int = 0
    spec_total: int = 0
    spec_missing: list[str] = field(default_factory=list)
    # Held-out results ({passed, total, failed}); scored only after every
    # variant finished. None when no held-out set was supplied.
    held_out: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AutomatedScores":
        smoke = d["smoke"]
        spec = d["spec"]
        held = d.get("held_out")
        return cls(
            smoke_pass=bool(smoke["pass"]),
            smoke_report=smoke.get("report"),
            spec_covered=int(spec["covered"]),
            spec_total=int(spec["total"]),
            spec_missing=list(spec.get("missing", [])),
            held_out=(
                {
                    "passed": int(held["passed"]),
                    "total": int(held["total"]),
                    "failed": list(held.get("failed", [])),
                }
                if held is not None
                else None
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        smoke: dict[str, Any] = {"pass": self.smoke_pass}
        if self.smoke_report is not None:
            smoke["report"] = self.smoke_report
        spec: dict[str, Any] = {
            "covered": self.spec_covered,
            "total": self.spec_total,
        }
        if self.spec_missing:
            spec["missing"] = list(self.spec_missing)
        out: dict[str, Any] = {"smoke": smoke, "spec": spec}
        if self.held_out is not None:
            out["held_out"] = {
                "passed": self.held_out["passed"],
                "total": self.held_out["total"],
                "failed": list(self.held_out.get("failed", [])),
            }
        return out


@dataclass
class VariantDescriptor:
    """In-memory record of one prototype variant.

    Mirrors ``contracts/schemas/variant-descriptor.schema.json``. The
    pattern checks for ``variant_id`` and ``branch`` are duplicated here
    because callers construct descriptors directly (not through JSON
    Schema validation) and we want a loud failure rather than a silent
    bad write into prototype-findings.md.
    """

    variant_id: str
    angle: str
    vendor: str
    branch: str
    automated_scores: AutomatedScores
    human_picks: dict[AspectName, bool]
    vendor_fallback: bool = False
    synthesis_hint: str | None = None
    # Model the variant ran on, resolved from its archetype tier; used to
    # decide the judge's model family. Optional for legacy descriptors.
    model: str | None = None

    def __post_init__(self) -> None:
        if not _VARIANT_ID_RE.match(self.variant_id):
            raise ValueError(
                f"Invalid variant_id={self.variant_id!r}; "
                "must match ^v[1-9][0-9]*$ (e.g. 'v1', 'v10')."
            )
        if not _BRANCH_RE.match(self.branch):
            raise ValueError(
                f"Invalid branch={self.branch!r}; "
                "must match ^prototype/.+/v[1-9][0-9]*$."
            )
        missing = [a for a in ASPECTS if a not in self.human_picks]
        if missing:
            raise ValueError(
                f"human_picks missing required aspects: {missing}"
            )
        extra = [k for k in self.human_picks if k not in ASPECTS]
        if extra:
            raise ValueError(
                f"human_picks has unknown aspects: {extra}"
            )

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "VariantDescriptor":
        return cls(
            variant_id=d["variant_id"],
            angle=d["angle"],
            vendor=d["vendor"],
            branch=d["branch"],
            automated_scores=AutomatedScores.from_dict(d["automated_scores"]),
            human_picks=dict(d["human_picks"]),
            vendor_fallback=bool(d.get("vendor_fallback", False)),
            synthesis_hint=d.get("synthesis_hint"),
            model=d.get("model"),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "variant_id": self.variant_id,
            "angle": self.angle,
            "vendor": self.vendor,
            "branch": self.branch,
            "automated_scores": self.automated_scores.to_dict(),
            "human_picks": dict(self.human_picks),
        }
        if self.vendor_fallback:
            out["vendor_fallback"] = True
        if self.synthesis_hint:
            out["synthesis_hint"] = self.synthesis_hint
        if self.model:
            out["model"] = self.model
        return out


def _variant_sort_key(variant_id: str) -> int:
    """Numeric sort key for variant IDs ('v3' < 'v10')."""
    return int(variant_id[1:])


def _aspect_pickers(
    descriptors: list[VariantDescriptor], aspect: str
) -> list[VariantDescriptor]:
    """Variants whose human_picks[aspect] is True, sorted by variant id."""
    pickers = [d for d in descriptors if d.human_picks.get(aspect)]
    return sorted(pickers, key=lambda d: _variant_sort_key(d.variant_id))


def _canonical_part(part: Any) -> str:
    """Normalize a graft part name; an aspect name (either spelling)
    canonicalizes to its ASPECTS form so it dedupes with aspect picks."""
    if not isinstance(part, str) or not part.strip():
        raise ValueError(f"graft part must be a non-blank string, got {part!r}")
    text = part.strip()
    as_aspect = text.lower().replace("-", "_")
    return as_aspect if as_aspect in ASPECTS else text


def _part_slug(part: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", part.lower()).strip("-")
    if not slug:
        raise ValueError(f"graft part {part!r} has no usable characters")
    return slug


def count_grafts(
    descriptors: list[VariantDescriptor],
    winner: str,
    named_grafts: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Return the deduplicated grafts a selection takes from non-winners.

    A graft is either a ``(variant_id, aspect)`` where a non-winner has
    ``human_picks[aspect]`` true, or an explicit named part
    ``{variant_id, part}`` from a non-winner. A named part equal to an
    aspect is the same graft as that aspect pick.

    Raises ValueError when the winner is unknown, a named graft cites the
    winner or an unknown variant, or a part name is blank. Does not apply
    the cap; see :func:`check_graft_cap`.
    """
    known = {d.variant_id for d in descriptors}
    if winner not in known:
        raise ValueError(
            f"winner {winner!r} is not one of the variants {sorted(known, key=_variant_sort_key)}"
        )
    grafts: set[tuple[str, str]] = set()
    for d in descriptors:
        if d.variant_id == winner:
            continue
        for aspect in ASPECTS:
            if d.human_picks.get(aspect):
                grafts.add((d.variant_id, aspect))
    for g in named_grafts or []:
        vid = g.get("variant_id") if isinstance(g, dict) else None
        if vid not in known:
            raise ValueError(f"graft cites unknown variant {vid!r}")
        if vid == winner:
            raise ValueError(
                f"graft cites the winner {winner!r}; a graft must come from a non-winning variant"
            )
        grafts.add((vid, _canonical_part(g.get("part"))))
    return [
        {"variant_id": vid, "part": part}
        for vid, part in sorted(grafts, key=lambda t: (_variant_sort_key(t[0]), t[1]))
    ]


def check_graft_cap(
    descriptors: list[VariantDescriptor],
    winner: str,
    named_grafts: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """count_grafts, then refuse more than MAX_GRAFTS (GraftLimitExceeded)."""
    grafts = count_grafts(descriptors, winner, named_grafts)
    if len(grafts) > MAX_GRAFTS:
        listed = ", ".join(f"{g['variant_id']}:{g['part']}" for g in grafts)
        raise GraftLimitExceeded(
            f"{len(grafts)} parts taken from non-winning variants ({listed}); "
            f"at most {MAX_GRAFTS} are allowed. Pick a different winner, drop "
            "grafts, or leave the aspect for /iterate-on-plan to rewrite."
        )
    return grafts


def divergence_score(changed_paths: dict[str, Any]) -> float | None:
    """Mean pairwise Jaccard distance of the variants' changed-path sets.

    Only variants with a non-empty set count. Returns None when fewer
    than two such variants exist; otherwise a value in [0, 1] rounded to
    four places (0 = identical sets, 1 = no shared path).
    """
    sets = [set(paths) for paths in changed_paths.values() if paths]
    if len(sets) < 2:
        return None
    distances = [1 - len(a & b) / len(a | b) for a, b in combinations(sets, 2)]
    return round(sum(distances) / len(distances), 4)


def validate_divergence_threshold(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"divergence threshold must be a number, got {value!r}")
    if not 0 <= value <= 1:
        raise ValueError(f"divergence threshold must be in [0, 1], got {value!r}")
    return float(value)


def synthesize_variants(
    descriptors: list[VariantDescriptor],
    change_id: str,
    arena: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Collapse N variants into a SynthesisPlan dict.

    Algorithm per aspect (data_model / api / tests / layout):
      - 0 variants picked  → source = 'rewrite'  (emit convergence.rewrite-<aspect>)
      - 1 variant picked   → source = that variant's id (no extra finding)
      - 2+ variants picked → source = lowest variant id (default tie-break),
                             emit convergence.merge-<aspect>-<vA>-and-<vB>
                             so iterate-on-plan can surface the disagreement
                             to the user during convergence refinement.

    The lowest-id tie-break is intentionally simple: the synthesis plan
    needs *some* default source for the schema, and the merge finding
    carries the genuinely interesting signal (multiple humans wanted
    this aspect from different variants — a real synthesis opportunity).

    With ``arena`` (the arena record from prototype-findings.md):
      - ``human_pick.winner`` must be a known variant and is the base:
        an aspect's source is the winner when the winner was picked for
        it, else the lowest non-winner picker (a counted graft);
      - more than MAX_GRAFTS grafts raises GraftLimitExceeded (fail closed);
      - each named non-aspect graft emits ``convergence.graft-<vid>-<part>``;
      - divergence is recomputed from ``divergence.changed_paths`` and a
        score above the threshold emits ``convergence.reframe`` (high).
    Without ``arena`` the behaviour is unchanged.
    """
    if not descriptors:
        raise ValueError(
            "synthesize_variants requires at least one descriptor"
        )

    winner: str | None = None
    grafts: list[dict[str, str]] = []
    if arena is not None:
        pick = arena.get("human_pick") or {}
        if pick.get("picked_by") != "human":
            raise ValueError("arena human_pick.picked_by must be 'human'")
        winner = pick.get("winner")
        grafts = check_graft_cap(descriptors, str(winner), pick.get("grafts"))

    per_aspect_picks: dict[str, dict[str, Any]] = {}
    recommended_findings: list[dict[str, Any]] = []

    for aspect in ASPECTS:
        pickers = _aspect_pickers(descriptors, aspect)
        if winner is not None:
            # Named aspect grafts count as picks for that aspect.
            named = {g["variant_id"] for g in grafts if g["part"] == aspect}
            extra = [d for d in descriptors if d.variant_id in named and d not in pickers]
            pickers = sorted(pickers + extra, key=lambda d: _variant_sort_key(d.variant_id))
        if not pickers:
            per_aspect_picks[aspect] = {
                "source": "rewrite",
                "rationale": f"no variant was selected for {aspect}",
            }
            recommended_findings.append({
                "type": f"convergence.rewrite-{aspect.replace('_', '-')}",
                "criticality": "medium",
                "description": (
                    f"No variant was selected for {aspect}; iterate-on-plan "
                    "should rewrite this aspect from other context."
                ),
                "source_variants": [],
            })
            continue

        source = pickers[0]
        if winner is not None:
            source = next((p for p in pickers if p.variant_id == winner), pickers[0])
        per_aspect_picks[aspect] = {"source": source.variant_id}

        if len(pickers) > 1:
            ids = [p.variant_id for p in pickers]
            joined = "-and-".join(ids)
            recommended_findings.append({
                "type": f"convergence.merge-{aspect.replace('_', '-')}-{joined}",
                "criticality": "high",
                "description": (
                    f"{len(pickers)} variants were picked for {aspect} "
                    f"({', '.join(ids)}); default source is {source.variant_id} "
                    "but iterate-on-plan should consider merging contributions."
                ),
                "source_variants": ids,
            })

    for g in grafts:
        if g["part"] in ASPECTS:
            continue
        recommended_findings.append({
            "type": f"convergence.graft-{g['variant_id']}-{_part_slug(g['part'])}",
            "criticality": "medium",
            "description": (
                f"Graft the named part '{g['part']}' from {g['variant_id']} onto "
                f"winner {winner}."
            ),
            "source_variants": [g["variant_id"]],
        })

    divergence: dict[str, Any] | None = None
    if arena is not None and arena.get("divergence") is not None:
        div = arena["divergence"]
        threshold = validate_divergence_threshold(div.get("threshold", DEFAULT_DIVERGENCE_THRESHOLD))
        paths = div.get("changed_paths") or {}
        score = divergence_score(paths)
        reframe = score is not None and score > threshold
        divergence = {"score": score, "threshold": threshold, "reframe": reframe}
        if reframe:
            usable = sorted((v for v, p in paths.items() if p), key=_variant_sort_key)
            recommended_findings.append({
                "type": "convergence.reframe",
                "criticality": "high",
                "description": (
                    f"Variants diverge (mean pairwise Jaccard distance {score} > "
                    f"threshold {threshold}); they disagree on structure, so "
                    "reframe the plan before converging on a winner."
                ),
                "source_variants": usable,
            })

    plan: dict[str, Any] = {
        "change_id": change_id,
        "per_aspect_picks": per_aspect_picks,
        "recommended_findings": recommended_findings,
    }

    hints = [d.synthesis_hint for d in descriptors if d.synthesis_hint]
    if hints:
        plan["synthesis_notes"] = " | ".join(hints)

    if winner is not None:
        plan["winner"] = winner
        plan["grafts"] = grafts
    if divergence is not None:
        plan["divergence"] = divergence

    return plan


__all__ = [
    "ASPECTS",
    "DEFAULT_DIVERGENCE_THRESHOLD",
    "DIVERGENCE_METRIC",
    "MAX_GRAFTS",
    "AspectName",
    "AutomatedScores",
    "GraftLimitExceeded",
    "VariantDescriptor",
    "check_graft_cap",
    "count_grafts",
    "divergence_score",
    "synthesize_variants",
    "validate_divergence_threshold",
]
