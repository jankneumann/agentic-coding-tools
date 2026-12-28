"""Optional cross-family judge for /prototype-feature (arena discipline D3).

The judge is advisory. It reads the finished variants and recommends one,
and its verdict is recorded beside the human pick in prototype-findings.md.
It never decides the winner: ``collect_outcomes.build_arena_record`` takes
the winner from the human pick only.

Selection reuses the shared cross-family rule in
``skills/shared/model_independence.py``. This module defines no family
table and names no model ids: the judge's tier comes from its archetype in
``agent-coordinator/archetypes.yaml`` and the model from that tier.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

_THIS_DIR = Path(__file__).resolve().parent
_SKILLS_ROOT = _THIS_DIR.parents[1]
if str(_SKILLS_ROOT) not in sys.path:
    sys.path.insert(0, str(_SKILLS_ROOT))

from shared.model_independence import (  # noqa: E402
    archetype_tier,
    check_independence,
    model_family,
    pick_cross_family_provider,
    resolve_tier_identity,
)

DEFAULT_JUDGE_ARCHETYPE: Final[str] = "reviewer"
DEFAULT_VARIANT_ARCHETYPE: Final[str] = "implementer"
FALLBACK_TIER: Final[str] = "premium"
_VARIANT_ID_RE: Final[re.Pattern[str]] = re.compile(r"^v[1-9][0-9]*$")


def variant_identity(
    vendor: str,
    *,
    archetype: str = DEFAULT_VARIANT_ARCHETYPE,
    archetypes_path: Path | None = None,
) -> dict[str, Any]:
    """``{vendor, model}`` for a variant that ran on ``vendor``.

    The model is what the variant archetype's tier resolves to for that
    vendor in archetypes.yaml; it is recorded on the descriptor's ``model``.
    """
    tier = archetype_tier(archetype, path=archetypes_path) or FALLBACK_TIER
    identity = resolve_tier_identity(vendor, tier, path=archetypes_path)
    return {"vendor": vendor, "model": identity["model"]}


def select_judge(
    variant_identities: Sequence[Mapping[str, Any]],
    *,
    archetype: str = DEFAULT_JUDGE_ARCHETYPE,
    available: Iterable[str] | None = None,
    archetypes_path: Path | None = None,
) -> dict[str, Any]:
    """Choose a judge from a model family no variant used.

    Returns ``{"status": "selected", vendor, model, tier, family, thinking,
    independence}`` only when the shared rule says ``independent``. Every
    other path returns ``{"status": "unavailable", "reason", ...}`` and no
    judge runs.
    """
    tier = archetype_tier(archetype, path=archetypes_path) or FALLBACK_TIER
    authors = [dict(v) for v in variant_identities if isinstance(v, Mapping)]
    base: dict[str, Any] = {"archetype": archetype, "tier": tier}
    if not authors:
        return {**base, "status": "unavailable", "reason": "no variant identities supplied"}

    # A variant whose family is unknown contributes nothing to the exclusion
    # set here; check_independence below then returns ``unknown`` for it, so
    # an undeterminable variant can never be paired with a judge.
    families = [model_family(vendor=a.get("vendor"), model=a.get("model")) for a in authors]
    choice = pick_cross_family_provider(
        excluded_families=families,
        tier=tier,
        available=list(available) if available is not None else None,
        path=archetypes_path,
    )
    if choice is None:
        excluded = ", ".join(sorted({f for f in families if f}))
        return {
            **base,
            "status": "unavailable",
            "reason": f"no available judge outside variant families {excluded}",
        }

    checker = {"vendor": choice["provider"], "model": choice["model"]}
    verdict = check_independence(authors, checker)
    if not verdict.independent:
        return {
            **base,
            "status": "unavailable",
            "reason": verdict.reason,
            "independence": verdict.to_dict(),
        }
    return {
        **base,
        "status": "selected",
        "vendor": choice["provider"],
        "model": choice["model"],
        "thinking": choice.get("thinking"),
        "family": choice["family"],
        "independence": verdict.to_dict(),
    }


def render_judge_prompt(change_id: str, variant_ids: Sequence[str]) -> str:
    """Prompt asking the judge for exactly one variant id and a rationale."""
    ids = ", ".join(variant_ids)
    return f"""You are reviewing competing prototype variants for OpenSpec change {change_id}.

Variants: {ids}. Each lives on branch prototype/{change_id}/<variant-id>.
Read the approved proposal (proposal.md, design.md, specs/, tasks.md) and
each variant's diff against the base branch.

Recommend the ONE variant that should become the base for implementation.
Your recommendation is advisory; a person makes the final pick.

Answer with JSON only, in exactly this shape:
{{"recommendation": "<one of: {ids}>", "rationale": "<two or three sentences>"}}
"""


def _extract_json(text: str) -> Any:
    fenced = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
    candidates = [fenced.group(1)] if fenced else []
    brace = re.search(r"\{.*\}", text, re.DOTALL)
    if brace:
        candidates.append(brace.group(0))
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def parse_judge_verdict(text: str, variant_ids: Sequence[str]) -> dict[str, Any]:
    """Parse the judge's reply. Never raises.

    ``{"status": "recorded", "recommendation", "rationale"}`` for a known
    variant id; otherwise ``{"status": "invalid", "reason", ...}`` with the
    recommendation set to None.
    """
    known = set(variant_ids)
    data = _extract_json(text or "")
    if not isinstance(data, dict):
        return {"status": "invalid", "recommendation": None, "rationale": None,
                "reason": "judge reply held no JSON object"}
    rec = data.get("recommendation")
    rationale = data.get("rationale")
    rationale = rationale.strip() if isinstance(rationale, str) and rationale.strip() else None
    if not isinstance(rec, str) or not _VARIANT_ID_RE.match(rec) or rec not in known:
        return {"status": "invalid", "recommendation": None, "rationale": rationale,
                "reason": f"judge recommended {rec!r}, not one of {sorted(known)}"}
    return {"status": "recorded", "recommendation": rec, "rationale": rationale, "reason": None}


def judge_record(selection: Mapping[str, Any] | None, verdict: Mapping[str, Any] | None) -> dict[str, Any]:
    """The arena record's ``judge`` block.

    ``selection`` None means the judge was not enabled. A selection that is
    not ``selected`` records ``unavailable`` with its reason.
    """
    if selection is None:
        return {"status": "disabled"}
    if selection.get("status") != "selected":
        return {
            "status": "unavailable",
            "tier": selection.get("tier"),
            "independence": selection.get("independence"),
            "recommendation": None,
            "reason": selection.get("reason"),
        }
    verdict = verdict or {"status": "invalid", "recommendation": None, "rationale": None,
                          "reason": "judge returned no verdict"}
    return {
        "status": verdict["status"],
        "vendor": selection.get("vendor"),
        "model": selection.get("model"),
        "tier": selection.get("tier"),
        "family": selection.get("family"),
        "independence": selection.get("independence"),
        "recommendation": verdict.get("recommendation"),
        "rationale": verdict.get("rationale"),
        "reason": verdict.get("reason"),
    }


__all__ = [
    "DEFAULT_JUDGE_ARCHETYPE",
    "DEFAULT_VARIANT_ARCHETYPE",
    "judge_record",
    "parse_judge_verdict",
    "render_judge_prompt",
    "select_judge",
    "variant_identity",
]
