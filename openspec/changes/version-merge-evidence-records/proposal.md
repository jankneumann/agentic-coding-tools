# Change: version-merge-evidence-records

## Why

`pin-verdict-binding-to-the-reviewed-diff` (#801) gives every verdict binding and every
piece of Gate.MERGE evidence a pinned `merge_base_sha`. A head that moved by a pure
rebase is classified `rebased` and keeps its authorization. Two gaps remain:

1. **Autopilot evidence is always legacy.** `verified_head_context`
   (`autopilot.py:2009-2014`) copies only head, patch-id, base and bound_at out of
   `head_evidence`. `verified_head_from_context` (`autopilot.py:2025-2030`) rebuilds the
   record from those four keys. So `merge_base_sha` is dropped, and a human's Gate.MERGE
   authorization is lost on the first rebase, even when the content is unchanged. The
   tests that expect `rebased` (`test_verified_head_merge.py:139-156`) pass only because
   they write the field into their fixtures by hand.
2. **A reused authorization leaves no trace.** When a verdict or a Gate.MERGE
   authorization is reused across a rebase, nothing records which head was found
   equivalent, or when. The record still names only the head the human or vendor saw.
   Both stored shapes are written once and then only read:
   - the reuse path in `execute_plan.py:675-696` never writes the binding back;
   - `merge_pr._verified_head_check` never writes `loop-state.json`.

   After a merge, the only way to tell that the merged head is not the authorized head is
   to compare SHAs by hand.

The operator chose an **audit trail of rebases** as the goal (discovery, 2026-12-27).
The authorized version is never overwritten, and each head later found equivalent to it
is appended with a link to its predecessor. Old records without `merge_base_sha` are
**not** upgraded. They stay single-version chains that match only an unchanged head, as
#801 defines.

## What Changes

- **Pass-through.** `verified_head_context` and `verified_head_from_context` carry
  `merge_base_sha`, so new autopilot evidence is a full pinned record.
- **Versioned record (`schema_version: 2`).** Verdict bindings and `verified_head`
  evidence become `{schema_version: 2, versions: [...]}`:
  - `versions[0]` is the authorized record, exactly today's shape.
  - Each later version is `{head_sha, merge_base_sha, patch_id, bound_at, link: {from,
    relation: "rebased", checked_at}}`, where `link.from` is the previous version's head.
- **Append rule.** A version is appended only when the check classifies the live head
  `rebased` against `versions[0]` and the live head is not already in the chain.
  `patch_id` is the same in every version.
- **Chain validation fails closed.** A chain is invalid if any of these hold:
  - a broken link;
  - a differing `patch_id`;
  - a missing `merge_base_sha` after `versions[0]`;
  - a duplicate head;
  - more than 64 versions.

  An invalid chain classifies as `stale`, whatever the live head.
- **Read compatibility, no migration.** A v1 record (today's flat dict) reads as a
  one-version chain. Writers emit v2 only when they append. A record that is never
  rebased keeps its v1 bytes.
- **One shared helper.** `skills/merge-pull-requests/scripts/record_chain.py` provides:
  - `as_chain(record)`;
  - `authorized(chain)`;
  - `latest(chain)`;
  - `validate_chain(chain)`;
  - `append_rebased(chain, revision, *, now)`.

  It is used by `verdict_binding`, `merge_evidence.check_evidence`, `stack_prefix`, and
  `execution_safety.vendor_review_block_reason`.
- **Locked atomic writers.**
  - **Verdict bindings:** `execute_plan`'s reuse path appends through the existing
    `plan_storage` lock.
  - **`loop-state.json`:** this gets one shared advisory lock and an atomic write
    (temp file plus `os.replace`), the pattern in `project-context-runtime/scripts/atomic.py`.
  - **`save_state`:** autopilot's `save_state` takes the same lock, and keeps an on-disk
    `verified_head` chain that extends its in-memory one. That way a `merge_pr` append is
    never lost to a later autopilot save.
  - **`merge_pr`:** `merge_pr._verified_head_check` appends there before it merges.
- **Spec deltas.** MODIFY "Verdict Binding and Currency" and "Verified-Head Merge Refusal"
  (merge-pull-requests), and "Gate.MERGE Verified-Head Evidence" (skill-workflow).
  Coordination note for `add-orchestrator-adjudication-review-gate` D5: its adjudication
  verdicts read through `record_chain`.

## Sequencing

This branch is stacked on #801 (`openspec/pin-verdict-binding-to-the-reviewed-diff`).
Implementation starts only after two things are true:
- #801 has merged and this branch has been rebased onto `main`;
- `land-verified-stack-prefixes-via-gate-merge` has been archived, so "Verified-Head Merge
  Refusal" and "Gate.MERGE Verified-Head Evidence" exist in `openspec/specs/` for these
  deltas to MODIFY.

Before #801 merges, its base must not be deleted while this branch targets it (see the
`merge_pr.py` stacked-dependant incident, #771).

## Approaches Considered

### Approach 1: Inline version chain with locked atomic writes (Recommended)

**Description:** The chain lives inside the record it versions: the plan node's
`vendor_verdict.binding`, and `goal_gate.evidence.verified_head`. One helper module owns
the shape, the invariants, and the append rule. Each storage location gets a locked
atomic writer.

**Pros:**
- Each record carries its own history. A reader needs nothing besides the record to see
  what was authorized and what was later checked against it.
- Matches the operator's choice of a locked atomic write.
- One helper serves both record kinds and the stack-prefix view, so the invariants are
  written once.
- v1 records keep working byte-for-byte; nothing is migrated.

**Cons:**
- `loop-state.json` gains a second writer, which needs a lock and a merge rule in
  `save_state` against lost updates.
- Every reader of `binding["head_sha"]` must go through `authorized()`. That is about
  6 call sites and around 10 test fixtures.

**Effort:** M

### Approach 2: Sidecar append-only audit log

**Description:** Records stay single-version. Each `rebased` match appends a JSONL row to
`verified-head-log.jsonl` next to the record. Readers fold the log in only for display.

**Pros:**
- Never rewrites `loop-state.json` or the plan node, so there is no lost-update risk.
- The smallest change to existing readers.

**Cons:**
- The record and its history can drift apart: the log can be deleted, left uncommitted,
  or copied without the record.
- A second file per change directory that bookkeeping and patch-id exclusions must learn
  about.
- The operator chose a locked atomic write over this option.

**Effort:** S

### Approach 3: Version only verdict bindings

**Description:** Chain the merge-plan bindings, which already have a locked writer.
Autopilot gets only the `merge_base_sha` pass-through.

**Pros:**
- No new writer on `loop-state.json`.

**Cons:**
- No audit trail for the human Gate.MERGE authorization, the record where an audit trail
  matters most.
- Two record kinds with different shapes for the same concept.

**Effort:** S

### Recommendation

Approach 1. It is the only option that keeps the audit trail attached to the record it
explains, and it covers the human authorization, not just vendor verdicts. Its main cost,
the second writer on `loop-state.json`, is bounded: autopilot never merges, and `merge_pr`
runs only after Gate.MERGE has recorded its authorization. The lock and the
extend-only merge rule remove the remaining interleaving risk.

## Non-Functional Requirements

| Attribute | Metric | Target | Verifying phase |
|---|---|---|---|
| Compatibility | v1 records accepted, classified and left unrewritten when not rebased | 100% of existing fixtures pass unchanged | implement (test suite) |
| Resilience | Lost appends under an interleaved `merge_pr` append and autopilot `save_state` | 0 in a two-process property test | implement |
| Safety | A chain that violates any invariant classifies `stale` | every invariant has a failing-chain test | implement |
| Size | Versions per chain | ≤ 64; at the limit the chain is invalid and the record classifies `stale` | implement |

## Impact

- Affected specs: `merge-pull-requests`, `skill-workflow`.
- Affected code:
  - `skills/merge-pull-requests/scripts/`: `record_chain.py` (new), `verdict_binding.py`,
    `merge_evidence.py`, `execute_plan.py`, `execution_safety.py`, `stack_prefix.py`,
    `merge_pr.py`;
  - `skills/autopilot/scripts/autopilot.py`;
  - their tests.
- Docs: `skills/merge-pull-requests/references/verdict-binding.md` and
  `skills/autopilot/references/merge-evidence.md`.
- Rollback: revert the commits. v2 records written in the meantime still carry
  `versions[0]` in the v1 shape, so a one-line read shim, or deleting the v2 wrapper by
  hand, restores them. No other data migration is needed.
