# Parks: how a parked run is set and cleared

A park (`loop-state.json` field `park`, design D11) records why a dispatched run
stopped before it reached a gate: `permission_blocked` (the harness denied a tool
call) or `capability_unavailable` (fewer review lanes than the quorum). A park is
an oversight stop. `_apply_transition` raises `ParkActive` while it is set, so no
phase moves.

## Setting a park

`runner.py park <change-id> --kind ...` is the only command that sets `park`. It
has no clear option.

## Clearing a park

Only an **approved** `escalate_resume` answer from `runner.py gate-answer` clears
a park. There are two cases:

| Loop state | Approved `escalate_resume` | Rejected `escalate_resume` |
|---|---|---|
| Park, no pending gate | Clears the park; `--approval-ref` is optional (recorded when given). `--resume-at IMPLEMENT` applies `operator_accept` from PLAN_REVIEW. | Clears the park and enters ESCALATE with the note. |
| Park **and** a pending `escalate_resume` (the denial hit while answering it) | Clears the park **only with `--approval-ref gate-decision:<id>`**, then applies the gate's edge as usual. Without a ref: exit 2, nothing recorded, the park stays. | The park stays. The decision is recorded, `pending_gate` is cleared, and the run stays in ESCALATE. |

```bash
python3 "<skill-base-dir>/scripts/runner.py" gate-answer <change-id> \
  --gate escalate_resume --decision approved \
  --approval-ref gate-decision:<id> --note "<operator note>"
```

The approval ref is required in the second case because otherwise the parked
implementer could approve itself past the stop that exists to block it. A
dispatched child must still pass the ref its launch marker's `gate_answer`
carries; any other ref is refused. Answers to other gates never clear a park.

## Audit trail

When a pending-gate approval clears a park, two records show it:

- The `gate_decisions` entry for the approval (`resolution: console_approved`,
  `provenance: {source: human, approval_ref}`) carries the removed park as
  `cleared_park`.
- `phase_history` gains an entry like this:

```json
{"phase": "ESCALATE", "outcome": "park_cleared", "at": "<iso>",
 "park_kind": "permission_blocked", "gate": "escalate_resume",
 "approval_ref": "gate-decision:<id>", "decision_recorded_at": "<iso>"}
```
