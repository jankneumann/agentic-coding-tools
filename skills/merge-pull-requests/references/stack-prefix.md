# Landing a Stack Prefix

`execute_plan.py --execute <plan> --land-stack <top_pr>` lands the longest
verified prefix of a PR stack and stops at the first node that is not
verified. The stack is the top node plus every transitive `depends_on`
ancestor in `merge-plan.json`, ordered dependencies first (plan order breaks
ties).

```bash
# Report what would land; merges nothing.
python3 "<skill-base-dir>/scripts/execute_plan.py" --execute <plan> \
  --land-stack <top_pr> --dry-run [--approve-gate] [--proposal-accepted]
# Land the prefix.
python3 "<skill-base-dir>/scripts/execute_plan.py" --execute <plan> \
  --land-stack <top_pr> [--approve-gate] [--proposal-accepted]
```

## Which nodes land

A node is landable when all of these hold, checked against the live PR:

- its plan outcome is still `pending` or `in_progress`;
- its live head is a full SHA and, for reviewed nodes, its author is known;
- it is a cheap-path automation node (review waived by policy, exactly as
  `--pr` waives it), **or** its stored `vendor_verdict` passes the review
  predicate with a `current` or `rebased` binding
  ([verdict binding](verdict-binding.md)) and is independent of the live
  author.

Stored operator waivers are not counted for reviewed nodes: `--pr` honours a
stored waiver only when it replays the same claim, so a prefix that relied on
one could not be delivered. `--waive-review` is refused with `--land-stack`;
waive a node with `--pr <n> --waive-review ...` first.

## What the result reports

```json
{"action": "land_stack", "dry_run": false, "top": 12, "stack": [10, 11, 12],
 "land": [{"pr": 10, "basis": "verified verdict (current)"},
          {"pr": 11, "basis": "verified verdict (rebased)"}],
 "blocked": {"pr": 12, "reason": "no vendor review result and no review waiver recorded"},
 "unreached": [], "landed": [10, 11], "executions": [...]}
```

- `land` is the planned prefix with the evidence each node lands on.
- `blocked` is the first node that cannot land, with its reason; later nodes
  are `unreached` with `blocked below by #<n>`.
- Execution reuses `--pr` for each prefix node (gates, claims, merge pinned to
  the head). The reviewer is replaced by one that never dispatches: a verdict
  that goes stale between planning and execution blocks that node rather than
  starting a new vendor review. Execution stops at the first node that does
  not merge, and that node becomes `blocked`.
- Exit code: `0` when nothing is blocked, `2` otherwise.

Run the normal review path (`vendor_review.py`, then `--pr`) for the blocked
node, then rerun `--land-stack` for the rest.
