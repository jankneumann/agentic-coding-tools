#!/usr/bin/env python3
"""Choose a cross-family auditor for audit-choices from archetypes.yaml.

The orchestrating agent runs this before dispatching the auditor. It answers
"which vendor and model should audit this change?" so that the auditor is a
different model family from the author, with the model taken from the
archetypes.yaml tier of the auditor archetype (``reviewer`` by default)
rather than from any constant.

Output (JSON on stdout) is one of:

* ``{"status": "cross-family", "vendor", "model", "tier", "family", ...}`` —
  dispatch the auditor on that vendor/model, then pass the same values to
  ``run_audit.py --auditor-vendor/--auditor-model``.
* ``{"status": "degraded", "dispatch_mode": "inline-fallback",
  "degraded_reason", ...}`` — no dispatchable vendor of another family. The
  audit may still run inline, but only when recorded as degraded with this
  reason; ``run_audit.py`` refuses a same-family audit otherwise.

Exit code is always 0 (the audit never blocks, D6).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_SKILLS_ROOT = _THIS_DIR.parents[1]
if str(_SKILLS_ROOT) not in sys.path:
    sys.path.insert(0, str(_SKILLS_ROOT))

from shared.model_independence import (  # noqa: E402
    archetype_tier,
    model_family,
    pick_cross_family_provider,
)

DEFAULT_ARCHETYPE = "reviewer"


def select_auditor(
    *,
    author_vendor: str | None,
    author_model: str | None = None,
    archetype: str = DEFAULT_ARCHETYPE,
    available: list[str] | None = None,
    archetypes_path: Path | None = None,
) -> dict[str, Any]:
    """Return the auditor recommendation described in the module docstring."""
    tier = archetype_tier(archetype, path=archetypes_path) or "premium"
    author_family = model_family(vendor=author_vendor, model=author_model)
    base: dict[str, Any] = {
        "archetype": archetype,
        "tier": tier,
        "author_vendor": author_vendor,
        "author_family": author_family,
    }
    if author_family is None:
        return {
            **base,
            "status": "degraded",
            "dispatch_mode": "inline-fallback",
            "degraded_reason": (
                f"author family unknown for vendor={author_vendor} model={author_model}; "
                "independence cannot be shown"
            ),
        }
    choice = pick_cross_family_provider(
        excluded_families=[author_family],
        tier=tier,
        available=available,
        path=archetypes_path,
    )
    if choice is None:
        scope = f"among available vendors {sorted(available)}" if available is not None else ""
        return {
            **base,
            "status": "degraded",
            "dispatch_mode": "inline-fallback",
            "degraded_reason": (
                f"no dispatchable auditor outside family {author_family} {scope}".rstrip()
            ),
        }
    return {
        **base,
        "status": "cross-family",
        "vendor": choice["provider"],
        "model": choice["model"],
        "thinking": choice["thinking"],
        "family": choice["family"],
    }


def _cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Pick a cross-family audit-choices auditor")
    p.add_argument("--author-vendor", required=True)
    p.add_argument("--author-model")
    p.add_argument("--archetype", default=DEFAULT_ARCHETYPE)
    p.add_argument(
        "--available",
        help="comma-separated vendors that can be dispatched now (default: every roster vendor)",
    )
    args = p.parse_args(argv)
    available = (
        [v.strip() for v in args.available.split(",") if v.strip()]
        if args.available is not None
        else None
    )
    try:
        result = select_auditor(
            author_vendor=args.author_vendor,
            author_model=args.author_model,
            archetype=args.archetype,
            available=available,
        )
    except Exception as exc:  # noqa: BLE001 - D6: never blocks
        result = {
            "status": "degraded",
            "dispatch_mode": "inline-fallback",
            "degraded_reason": f"auditor selection failed: {exc}",
        }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
