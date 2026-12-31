"""Signature-level contract for skills/autopilot/scripts/effects_park.py (design D9)."""

from typing import Callable

# The shared module's Escalation type; autopilot depends on shared, never the reverse.
from shared.effects_journal import Escalation


def park_on_quarantine(change_id: str) -> Callable[[Escalation], None]:
    """Return a ParkHook that parks the run through the existing `runner.py escalate`
    command path with `escalation.text` as the reason. Raises on a non-zero exit, or when
    the run is already DONE and was not parked, so the journal reports the hook failure as a
    warning and calls the hook again next time; the quarantined entry is already durable.
    A repeat for a parked run keeps its first reason and adds one phase-history entry.
    Never writes loop-state.json by any other path."""
    ...
