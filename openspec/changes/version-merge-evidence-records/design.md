# Design: version-merge-evidence-records

## Context

After #801, two stored records decide whether a merge may proceed on a head other than
the one that was reviewed or authorized:

| Record | Stored in | Written by | Read by |
|---|---|---|---|
| verdict binding | `merge-plan.json` → `nodes[].state.vendor_verdict.binding` | `execute_plan` (`bind` :741, `bind_unreviewed` :652), under the `plan_storage` lock | `execute_plan` reuse path (:675-696), `execution_safety.vendor_review_block_reason`, `stack_prefix` (:113-133) |
| verified-head evidence | `<change>/loop-state.json` → `goal_gate.evidence.verified_head` | `autopilot.record_merge_authorization` (:2033), via a plain `write_text` in `save_state` (:177) | `merge_pr._verified_head_check` (:818) |

Both records are written once. A `rebased` match is accepted and then forgotten.

The pass-through gap: `verified_head_context` (:1984) and `verified_head_from_context`
(:2019) drop `merge_base_sha`, so every autopilot record is legacy and never `rebased`.

## Goals / Non-Goals

**Goals**

- Autopilot evidence carries `merge_base_sha`.
- Every head accepted as `rebased` is recorded on the record it was checked against,
  with a link to its predecessor. The authorized version is never rewritten.
- `loop-state.json` writes cannot interleave or lose an append.

**Non-Goals**

- Upgrading legacy records that lack `merge_base_sha`. The operator deselected this.
  Such records stay one-version chains under #801 D4.
- Changing any currency outcome. The chain is an audit trail, not a new trust rule.
- Coordinator-backed (multi-host) storage.

## Decisions

### D1: Record shape: `{schema_version: 2, versions: [...]}`; v1 is a one-version chain

`versions[0]` is the authorized record in today's flat shape, unchanged. A later
version is:

```json
{"head_sha": "<40hex>", "merge_base_sha": "<40hex>", "patch_id": "<hex>",
 "bound_at": "<iso8601>",
 "link": {"from": "<prev head_sha>", "relation": "rebased", "checked_at": "<iso8601>"}}
```

A dict without `schema_version` (or with `schema_version: 1`) is read as
`[record]`. Any other `schema_version` is rejected as invalid, so it is read as
`stale`. Writers emit v2 only when they append. A record that is never rebased keeps its
bytes, so every existing fixture and stored plan stays valid with no migration.

`relation` is a closed enum with one member. It is a field, not an implication, so that
a later change can add a relation without a schema bump. Validation rejects unknown
values until then.

### D2: Classify against `versions[0]`; the chain cannot change an outcome

Every version must carry `versions[0]`'s patch-id. So "`rebased` against the latest
version" and "`rebased` against `versions[0]`" give the same answer whenever the
authorized record has `merge_base_sha`. Classifying against `versions[0]` has two
advantages:

- The trust decision reads only the record a human or vendor actually approved.
- A corrupted tail cannot make an outcome *more* permissive.

The tail only adds failure modes: an invalid chain is `stale` (D3).

The `stale` reason names `versions[0]`'s head, which is the head that was reviewed.

### D3: Chain validation fails closed

`validate_chain` returns a list of violations. An empty list means valid. The
violations are:

- `link.from` is not the previous version's `head_sha`;
- `relation` is not `rebased`;
- `patch_id` differs from `versions[0]`'s;
- a version after `versions[0]` has a missing or non-40-hex `merge_base_sha`;
- a duplicate `head_sha`;
- `len(versions) > 64`;
- `versions` is not a non-empty list.

`verdict_currency` returns `stale` for any violation, *before* looking at heads. That
includes a live head equal to `versions[0]`'s: a tampered record is not trusted
anywhere.

The limit of 64 is far above any realistic number of rebases for one PR. A chain at the
limit is rejected rather than truncated, because truncating would silently delete audit
history.

### D4: One helper module, `record_chain.py`

The module lives in `skills/merge-pull-requests/scripts/`, next to `verdict_binding.py`.
Its API is pure: no I/O and no clock reads.

```python
as_chain(record: dict) -> dict              # v1 → v2 view, without mutating the input
authorized(record: dict) -> dict            # versions[0]
latest(record: dict) -> dict                # versions[-1]
heads(record: dict) -> list[str]
validate_chain(record: dict) -> list[str]   # violations
append_rebased(record: dict, revision: PinnedRevision, *, now: str) -> dict
    # returns a NEW v2 record; raises ValueError if the revision's patch-id differs,
    # its merge_base_sha is missing, or its head is already present
```

`verdict_currency`, `check_evidence`, `stack_prefix`, and
`vendor_review_block_reason` read heads through `authorized()`. `stack_prefix`
currently spreads `**binding` into its view. It spreads `**authorized(binding)` and
adds `chain_length`.

`append_rebased` does not decide *whether* to append. The caller does that from the
currency result (D6, D7). Keeping the decision with the caller lets each caller
choose what an append failure means.

### D5: `loop-state.json` gets one lock and an atomic write

New module: `skills/merge-pull-requests/scripts/loop_state_io.py`.

- `locked_update(path, mutate)`:
  - takes an exclusive `fcntl.flock` on `<path>.lock`;
  - reads the JSON;
  - calls `mutate(data) -> data`;
  - writes a same-directory temp file, fsyncs it, `os.replace`s it, and fsyncs the
    directory.

  This is the `project-context-runtime/scripts/atomic.py` pattern, re-implemented in
  about 30 lines rather than imported. That skill is not a dependency of either caller,
  and cross-skill imports here are loaded by file path.
- `save_state` in autopilot loads `loop_state_io` by file path, the same way
  `_load_merge_evidence` loads `merge_evidence`. Its mutate function is:
  - the in-memory state replaces the file;
  - **except** `goal_gate.evidence.verified_head`. If the on-disk chain is valid,
    `authorized()` is equal on both sides, and the in-memory heads are a prefix of the
    on-disk heads, then the on-disk chain is kept.

  That is the extend-only merge rule. Any other divergence takes the in-memory value,
  as `save_state` does today.

The `.lock` file is a new bookkeeping path. It is added to `bookkeeping_paths()` so the
patch-id stays stable, and to `.gitignore` under `openspec/changes/**/loop-state.json.lock`.

### D6: `merge_pr` appends before it merges, and refuses on a failed write

In `_verified_head_check`, after `check_evidence` returns `rebased` and the live head is
not in `heads()`:

1. Call `locked_update(loop_state_path, append)`. The mutate function re-reads the
   evidence inside the lock and re-validates it before appending, so a concurrent
   writer cannot be overwritten.
2. On success, proceed to the pinned merge.
3. On any exception or violation, refuse with
   `verified head evidence write failed: <reason>`.

The refusal follows from the operator's goal. A merge on a rebased head without a trace
is the gap this change closes, so the merge must not run without its record.
`--force` does not bypass the refusal, which matches how the mismatch refusal already
behaves.

The check result gains `appended: bool` and `chain_length: int`.

### D7: `execute_plan` reuse path appends under the plan lock

On the reuse path, when currency is `rebased` and the live head is not in the chain:

- replace `state.vendor_verdict.binding` with `append_rebased(...)`;
- persist it via `store.save(plan)` before merge dispatch.

The save is already locked (`plan_storage._save_locked`).

`bind_unreviewed` records have no `merge_base_sha`. They are never `rebased`, so they
never append. That is consistent with D2.

`validate_binding` accepts a v2 record by validating `authorized()` with today's rules,
plus `validate_chain`.

### D8: Pass `merge_base_sha` through autopilot

- `verified_head_context` adds `verified_merge_base_sha`.
- `verified_head_from_context` adds `merge_base_sha`.

When the field is absent from an older context, the record is written without it. That
is legacy and correct.

## Alternatives Considered

- **Sidecar JSONL log (proposal Approach 2).** Rejected at Gate 1: the history can drift
  away from the record it explains.
- **Bindings only (Approach 3).** Rejected at Gate 1: it leaves the human authorization
  without a trail.
- **Classify against `latest()`.** It gives the same outcome by D2, but it lets a
  corrupted tail participate in the trust decision.
- **Import `atomic.py` from project-context-runtime.** That adds a skill-to-skill
  dependency for about 30 lines. Duplicating them is cheaper than the coupling.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| A stale `.lock` file or a crashed holder blocks writes | `flock` is released by the kernel when the process dies; the file's presence alone never blocks |
| `save_state` gets slower (a lock plus fsync on every save) | Saves happen at phase boundaries, not in a tight loop; measured in the property test |
| The extend-only merge rule keeps a chain autopilot meant to discard | Autopilot never deletes evidence, except when it clears `goal_gate` entirely. That case takes the in-memory value, because a `None` chain is not a prefix of anything |
| Readers outside this change spread `binding` directly | `git grep` verification step: no `binding\["head_sha"\]` outside `record_chain` |
| `add-orchestrator-adjudication-review-gate` stores its own verdicts | Coordination note in its design D5: read through `record_chain.authorized()` |

## Migration Plan

- No data migration. v1 records are read as one-version chains. New autopilot evidence
  gains `merge_base_sha`.
- Rollback: revert. A v2 record left behind would be rejected by reverted readers, so
  `validate_binding` and the evidence check would treat it as malformed and block. To
  recover, replace the record with its `versions[0]`.
