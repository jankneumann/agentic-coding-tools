"""Child process for the effects-journal fault-injection suite.

Runs one effect through ``run_effect`` and SIGKILLs itself at a chosen point:

- ``after_started``: the ``started`` line is durable, the side effect has not
  happened yet.
- ``after_side_effect``: the side effect happened (one line appended to the
  counter file, fsynced), ``completed`` was never written.
- ``before_park``: the ``quarantined`` line is durable, the park hook has not
  been called yet. The effect must already be interrupted.
- ``after_park``: the park hook did its work (one line appended to the counter
  file, fsynced), its acknowledgement was never written.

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

    def on_append(entry: dict) -> None:
        if kill_point == "before_park" and entry["event"] == "quarantined":
            os.kill(os.getpid(), signal.SIGKILL)

    def count(word: str) -> None:
        with open(counter, "a", encoding="utf-8") as handle:
            handle.write(f"{word}\n")
            handle.flush()
            os.fsync(handle.fileno())

    journal = ej.EffectsJournal(journal_path, lock_dir=lock_dir, on_append=on_append)
    scope = ej.EffectScope("demo-change", "SUBMIT_PR", 7)

    def execute() -> dict:
        if kill_point == "after_started":
            os.kill(os.getpid(), signal.SIGKILL)
        count("child")
        os.kill(os.getpid(), signal.SIGKILL)
        return {}

    def park(_escalation: ej.Escalation) -> None:
        count("child")
        os.kill(os.getpid(), signal.SIGKILL)

    ej.run_effect(journal, scope, kind, TARGET, PAYLOAD, execute=execute, park=park)
    raise SystemExit("unreachable: the child must have been killed")


if __name__ == "__main__":
    main()
