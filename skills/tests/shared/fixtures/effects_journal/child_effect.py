"""Child process for the effects-journal fault-injection suite.

Runs one effect through ``run_effect`` and SIGKILLs itself at a chosen point:

- ``after_started``: the ``started`` line is durable, the side effect has not
  happened yet.
- ``after_side_effect``: the side effect happened (one line appended to the
  counter file, fsynced), ``completed`` was never written.

Usage: child_effect.py <shared-dir> <journal> <lock-dir> <kind> <kill-point> <counter>
"""

from __future__ import annotations

import os
import signal
import sys

TARGET = "openspec/demo-change"
PAYLOAD = {"head": "openspec/demo-change", "base": "main"}


def main() -> None:
    shared, journal_path, lock_dir, kind, kill_point, counter = sys.argv[1:7]
    sys.path.insert(0, shared)
    import effects_journal as ej

    journal = ej.EffectsJournal(journal_path, lock_dir=lock_dir)
    scope = ej.EffectScope("demo-change", "SUBMIT_PR", 7)

    def execute() -> dict:
        if kill_point == "after_started":
            os.kill(os.getpid(), signal.SIGKILL)
        with open(counter, "a", encoding="utf-8") as handle:
            handle.write("child\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.kill(os.getpid(), signal.SIGKILL)
        return {}

    ej.run_effect(journal, scope, kind, TARGET, PAYLOAD, execute=execute)
    raise SystemExit("unreachable: the child must have been killed")


if __name__ == "__main__":
    main()
