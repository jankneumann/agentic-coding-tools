"""Park an autopilot run when the effects journal quarantines an effect (design D9).

``park_on_quarantine(change_id)`` returns a ``ParkHook`` for
``shared.effects_journal`` (``run_effect(..., park=...)`` or
``EffectsJournal.resolve_interrupted(park=...)``). The hook parks the run
through the existing ``runner.py escalate`` command with the escalation's text
as the reason, so the loop state is written by its one canonical writer and the
ESCALATE transition, phase history entry and ``escalation_reason`` are exactly
those of any other host escalation. This module never writes
``loop-state.json`` itself.

The journal calls the hook only after the ``quarantined`` line is durable. A
non-zero exit raises, and so does a run that was already DONE and therefore was
not parked. The journal turns either into a ``park_hook_failed`` warning without
touching the quarantine, and calls the hook again the next time it handles the
effect. A repeat for a run that is already parked keeps its first reason and
adds one phase history entry.

Autopilot depends on ``shared``; ``shared.effects_journal`` never imports
autopilot.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shared.effects_journal import Escalation

_RUNNER = Path(__file__).resolve().parent / "runner.py"
_TIMEOUT_SECONDS = 120
_DETAIL_CHARS = 200
_NOT_PARKED = "not_parked: "


def park_on_quarantine(change_id: str) -> Callable[[Escalation], None]:
    """Return a hook that runs ``runner.py escalate --change-id ID --reason TEXT``.

    The command runs in the directory that is current when the hook is made,
    which is where ``runner.py`` resolves
    ``openspec/changes/<change_id>/loop-state.json``. A later ``chdir`` cannot
    make it park the same change in another worktree.
    Raises ``RuntimeError`` when the command exits non-zero, or exits 0 without
    parking the run because the run is already DONE.
    """

    root = Path.cwd()

    def park(escalation: Escalation) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_RUNNER),
                "escalate",
                "--change-id",
                change_id,
                "--reason",
                escalation.text,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
        if proc.returncode != 0:
            lines = proc.stderr.strip().splitlines()
            detail = lines[-1][:_DETAIL_CHARS] if lines else "no output"
            raise RuntimeError(f"runner.py escalate exited {proc.returncode}: {detail}")
        if proc.stdout.startswith(_NOT_PARKED):
            detail = proc.stdout.splitlines()[0][len(_NOT_PARKED) :]
            raise RuntimeError(f"runner.py escalate parked nothing: {detail}")

    return park
