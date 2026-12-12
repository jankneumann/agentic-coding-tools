"""One cross-family independence rule for every skill that pairs an author with a checker.

Two places in this repository need to know whether the model checking a piece
of work is independent of the model that produced it:

* ``merge-pull-requests``' verdict binding (author vs. reviewer), and
* ``audit-choices`` (author vs. decision-trail auditor).

They must agree, so the family table and the comparison live here and both
import them. "Independent" means *different model family*: two harnesses that
resolve to the same underlying model family (a Gemini CLI and Antigravity, say)
are not independent even though their vendor names differ.

Nothing in this module names a model id. Model ids come from
``agent-coordinator/archetypes.yaml`` through :mod:`shared.archetype_roster`;
the tables below only map *id prefixes* and *vendor names* to families.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

# Model-id prefix → family. Checked in order; first match wins.
FAMILY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("claude-", "anthropic"),
    ("gpt-", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("gemini-", "google"),
    ("grok-", "xai"),
    ("qwen", "qwen"),
)

# Vendor (dispatcher lane name) → family, for vendors bound to one family.
# ``pi`` and ``local`` are deliberately absent: they route to many families, so
# only the model id can say which one a given run used.
VENDOR_FAMILY: dict[str, str] = {
    "claude_code": "anthropic",
    "codex": "openai",
    "gemini": "google",
    "antigravity": "google",
    "grok": "xai",
}

# OpenRouter-style ``org/model`` slugs: the org names the family. Orgs whose
# slug spelling differs from the family name above are aliased.
_ORG_ALIASES: dict[str, str] = {
    "x-ai": "xai",
    "moonshotai": "moonshot",
    "meta-llama": "meta",
    "mistralai": "mistral",
}

# Transcript harness (collect-transcripts adapter name) → dispatcher vendor.
HARNESS_VENDOR: dict[str, str] = {
    "claude_code_cli": "claude_code",
    "claude_code_web": "claude_code",
    "codex_cli": "codex",
    "codex_web": "codex",
    "antigravity_cli": "antigravity",
    "grok_cli": "grok",
    "pi_cli": "pi",
}

IndependenceStatus = Literal["independent", "same_family", "unknown"]


def vendor_for_harness(harness: str | None) -> str | None:
    """Map a transcript harness name to the vendor lane that produced it."""
    if not harness:
        return None
    return HARNESS_VENDOR.get(harness)


def model_family(*, vendor: str | None = None, model: str | None = None) -> str | None:
    """Return the model family for a vendor/model pair, or None when unknown.

    The model id wins over the vendor, because a multi-family vendor (``pi``)
    and a mislabelled lane both carry the truth in the model id.
    """
    if model:
        lowered = model.strip().lower()
        for prefix, family in FAMILY_PREFIXES:
            if lowered.startswith(prefix):
                return family
        if "/" in lowered:
            org = lowered.split("/", 1)[0]
            if org:
                return _ORG_ALIASES.get(org, org)
    if vendor:
        return VENDOR_FAMILY.get(vendor)
    return None


@dataclass(frozen=True)
class IndependenceVerdict:
    """Outcome of comparing a checker against every author identity."""

    status: IndependenceStatus
    auditor_family: str | None
    author_families: list[str | None] = field(default_factory=list)
    reason: str = ""

    @property
    def independent(self) -> bool:
        return self.status == "independent"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _identity(entry: Mapping[str, Any] | None) -> tuple[str | None, str | None]:
    if not isinstance(entry, Mapping):
        return None, None
    vendor = entry.get("vendor") or None
    model = entry.get("model") or None
    return (str(vendor) if vendor else None, str(model) if model else None)


def check_independence(
    authors: Iterable[Mapping[str, Any]],
    checker: Mapping[str, Any],
) -> IndependenceVerdict:
    """Decide whether *checker* is a different model family from every author.

    Rules, applied per author:

    * both families known → same family is ``same_family``, else independent;
    * a family unknown on either side but the vendor names are equal →
      ``same_family`` (the same lane is never its own independent check);
    * otherwise the pair cannot be decided → ``unknown``.

    Any ``same_family`` pair makes the whole verdict ``same_family``; otherwise
    any undecidable pair makes it ``unknown``. No authors at all is ``unknown``.
    """
    c_vendor, c_model = _identity(checker)
    c_family = model_family(vendor=c_vendor, model=c_model)
    author_list = [a for a in authors if isinstance(a, Mapping)]
    families: list[str | None] = []
    undecided: list[str] = []
    for author in author_list:
        a_vendor, a_model = _identity(author)
        a_family = model_family(vendor=a_vendor, model=a_model)
        families.append(a_family)
        if a_family and c_family:
            if a_family == c_family:
                return IndependenceVerdict(
                    "same_family", c_family, families,
                    f"checker family {c_family} equals author family {a_family}",
                )
            continue
        if a_vendor and c_vendor and a_vendor == c_vendor:
            return IndependenceVerdict(
                "same_family", c_family, families,
                f"checker vendor {c_vendor} equals author vendor {a_vendor}",
            )
        undecided.append(a_vendor or a_model or "unidentified author")
    if not author_list:
        return IndependenceVerdict(
            "unknown", c_family, families, "author identity not supplied"
        )
    if c_family is None:
        return IndependenceVerdict(
            "unknown", None, families,
            f"checker family unknown for vendor={c_vendor} model={c_model}",
        )
    if undecided:
        return IndependenceVerdict(
            "unknown", c_family, families,
            "author family unknown for " + ", ".join(undecided),
        )
    return IndependenceVerdict(
        "independent", c_family, families,
        f"checker family {c_family} differs from author families "
        + ", ".join(sorted({f for f in families if f})),
    )


def archetype_tier(archetype: str, *, path: Path | None = None) -> str | None:
    """Return the tier name (``premium``…) an archetype declares in archetypes.yaml."""
    from shared.archetype_roster import load_archetypes_raw

    raw = load_archetypes_raw(str(path) if path else None)
    entry = (raw.get("archetypes") or {}).get(archetype)
    if isinstance(entry, Mapping):
        tier = entry.get("model")
        if isinstance(tier, str) and tier:
            return tier
    return None


def resolve_tier_identity(
    provider: str, tier: str, *, path: Path | None = None
) -> dict[str, Any]:
    """Resolve *provider*/*tier* to ``{provider, tier, model, thinking, family}``."""
    from shared.archetype_roster import resolve_tier_for_provider

    model, thinking = resolve_tier_for_provider(provider, tier, path=path)
    return {
        "provider": provider,
        "tier": tier,
        "model": model,
        "thinking": thinking,
        "family": model_family(vendor=provider, model=model),
    }


def pick_cross_family_provider(
    *,
    excluded_families: Iterable[str | None],
    tier: str,
    available: Iterable[str] | None = None,
    path: Path | None = None,
) -> dict[str, Any] | None:
    """Pick the first provider whose *tier* model is outside *excluded_families*.

    Providers are tried in ``model_aliases`` order (``local`` is skipped: it is
    not a dispatchable review lane). When *available* is given, only those
    providers are considered. A provider whose family cannot be determined is
    never picked, because its independence could not be shown afterwards.
    Returns ``None`` when no provider qualifies.
    """
    from shared.archetype_roster import model_aliases

    excluded = {f for f in excluded_families if f}
    allowed = set(available) if available is not None else None
    for provider in model_aliases(path):
        if provider == "local" or (allowed is not None and provider not in allowed):
            continue
        identity = resolve_tier_identity(provider, tier, path=path)
        if identity["model"] and identity["family"] and identity["family"] not in excluded:
            return identity
    return None
