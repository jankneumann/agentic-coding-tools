# Design: pin-verdict-binding-to-the-reviewed-diff

## Context

`bind-merge-verdicts-to-head-sha-and-patch-id` made a verdict carry
`(head_sha, patch_id)`. That pair is only meaningful if both halves describe the same
commit. Today they are read at different moments by different commands:

| Reader | Where | Names the head by SHA? |
|---|---|---|
| live head | `get_live_status` → `gh pr view --json headRefOid` | yes (this is the source of truth) |
| kernel patch-id, fresh path | `execute_plan.py:612-616` → `gh pr diff <n>` | **no** |
| kernel patch-id, reuse path | `execute_plan.py:658` → same closure | **no** |
| stack-prefix live view | `execute_plan.py:870-874` → `gh pr diff <n>` | **no** |
| Gate.MERGE verified head, live side | `merge_pr.py:853-859` → `gh pr diff <n>` | **no** |
| Gate.MERGE verified head, stored side | `merge_evidence.head_evidence` → local `git diff` | yes |
| vendor reviewers | prompt says `gh pr diff <n>` (`vendor_review.py:448`) | **no** |

Every "no" is a time-of-check/time-of-use gap. The stored side of the Gate.MERGE
evidence already does the right thing, and so does `review_worker.py:364`, which runs
`git diff base...head` inside a pinned checkout. This change makes every reader work
the way those two do.

Constraints:

- `gh` 2.45 has no `baseRefOid` in `gh pr view --json`, so the merge base is
  computed locally.
- `git fetch origin refs/pull/<n>/head` works against this remote. It was verified on
  #775, where `FETCH_HEAD` was the PR head.
- The kernel MUST NOT check out, commit to, or push the PR branch.

## Goals / Non-Goals

**Goals**

- A binding or evidence record cannot pair one head with another head's patch-id.
- Vendors review exactly the content the binding names.
- Every author identity on every commit constrains reviewer choice.
- No mutation of the PR (refresh) before a valid head SHA is established.

**Non-Goals**

- Changing what counts as eligible for vendor review. That belongs to
  `judge-multi-vendor-review-eligibility-for-pull-requests`.
- Changing the family table in `shared/model_independence.py`.
- Replacing `--match-head-commit`. It stays as the final guard at merge time.
- Coordinator-tier (multi-host) plan state.

## Decisions

### D1: `PinnedRevision` is the only carrier of a patch-id

```python
@dataclass(frozen=True)
class PinnedRevision:
    head_sha: str        # 40-hex, verified present in the object store
    merge_base_sha: str  # 40-hex
    patch_id: str | None # None only when the (stripped) diff is empty
```

It lives in `verdict_binding.py`, next to the existing `patch_id` helpers, because
`merge_evidence.py` and `stack_prefix.py` already import from there.

*Alternative:* a `TypedDict`. Rejected: it is mutable and it is easy to build one
by hand at a call site, which is exactly how a mismatched pair would come back.

### D2: `pin_revision` fetches, verifies, diffs, and does nothing else

```
pin_revision(pr, head_sha, *, base_ref, exclude=(), repo=".", git=_git) -> PinnedRevision | None
  1. git fetch --no-tags origin
         +refs/pull/<pr>/head:refs/merge-pr/pin/<pr>
         +refs/heads/<base_ref>:refs/remotes/origin/<base_ref>
  2. git cat-file -e <head_sha>^{commit}      # the SHA we were asked about, not the ref tip
  3. git merge-base refs/remotes/origin/<base_ref> <head_sha>
  4. git diff <merge_base> <head_sha>         # then strip `exclude` paths
  5. patch_id_from_diff(...)
```

- Step 2 checks the *requested* SHA, not the fetched tip. If the head moved during the
  fetch, the old SHA's objects are still present (they were reachable a moment ago),
  so the revision still describes the requested head. If they are not present, it
  returns `None`.
- The private ref namespace `refs/merge-pr/pin/<pr>` keeps the fetched objects
  reachable for later vendor reads without creating a local branch. It never touches
  `refs/heads/*`.
- `git` is injectable, so unit tests run against a temporary repository with real
  objects or against a fake.
- Any `CalledProcessError`, `OSError`, or empty output from steps 1–3 returns `None`.

`merge_evidence.head_evidence` keeps its signature and switches to the shared
diff-and-strip routine (`_pinned_patch_id(repo, merge_base, head_sha, exclude)`), so
both records hash identical bytes. It adds `merge_base_sha` to its output.

*Alternative:* `gh api .../compare`. Rejected at discovery: it truncates near 300
files, and its hunk format may differ from local `git diff`, which would make the
evidence and live patch-ids disagree.

### D3: `bind` takes a revision; currency checks that the live revision names the live head

```python
bind(review, *, revision: PinnedRevision, author, now=None) -> dict
verdict_currency(binding, live_head_sha: str | None, live_revision: PinnedRevision | None) -> Currency
vendor_review_block_reason(review, *, waiver, live_head_sha, live_revision) -> str | None
check_evidence(evidence, live_head_sha, live_revision) -> dict
```

Currency, in order:

1. Not a mapping, or no stored `head_sha` → `stale`.
2. Stored `head_sha == live_head_sha` → `current`. No patch-id is needed, so no fetch
   is needed either. Pinning stays lazy, as the memoized closure is today.
3. Stored record lacks `merge_base_sha` → `stale` (D4).
4. `live_revision is None` or `live_revision.head_sha != live_head_sha` → `stale`.
5. Both patch-ids are non-null and equal → `rebased`.
6. Otherwise → `stale`.

Step 4 is where the type cannot help and the runtime has to. Construction of the
stored side is already safe, because `bind` accepts nothing else. On the live side, a
caller might still pass a revision pinned to a different head than the one it is
merging, and step 4 makes that fail closed.

*Alternative:* `verdict_currency(binding, live: PinnedRevision)` with the head taken
from the revision. Rejected: it would force a fetch on every `current` check,
including the common unchanged-head case and the cheap path.

### D4: Legacy records are `current` or `stale`, never `rebased`

A record without `merge_base_sha` was written by code that read the patch-id
unpinned, so its patch-id may belong to another head. Its `head_sha`, though, was
read by SHA and is trustworthy. Finding 1 only does harm through the `rebased` branch.
So step 3 of D3 removes only that branch.

This keeps two in-flight populations working: stored plan verdicts and Gate.MERGE
evidence written by #784 before this lands, provided their head is unchanged.

*Alternative:* treat legacy records as wholly stale (the first draft of this
proposal). Rejected: every in-flight autopilot run would fail its verified-head
check until evidence was regenerated, and that buys no safety.

### D5: One dependency seam, `Dependencies.pin_revision`

`Dependencies.pr_diff: Callable[[int], str]` is replaced by
`pin_revision: Callable[[int, str], PinnedRevision | None]`, bound with the node's
base ref. Call sites:

| Call site | Head passed |
|---|---|
| reuse path (`execute_plan.py` ~:658) | live head, after the refresh and re-read |
| pre-dispatch (fresh path) | live head = pre-dispatch head; the same revision is later bound |
| stack-prefix `_LiveView.patch_id` | `entry["head_sha"]` captured in `_fetch` |
| `merge_pr._verified_head_check` | `live_head_sha`, with `exclude=bookkeeping_paths(change_id)` |

The fresh path no longer computes any patch-id after dispatch. It binds the
pre-dispatch revision, and only if `head_moved` is false.

The final predicate on the fresh path receives `live_revision=revision`, the
pre-dispatch revision. The live head equals its head, because `head_moved` is false,
so the result is `current`. Today that call passes `None`.

### D6: Gate before mutate; re-pin after refresh

The live-head gate moves to directly after `get_live_status` and before the
staleness and refresh block. It is the existing `missing_live_head` check:
`_SHA.fullmatch`, with the blocking reason unchanged.

After `refresh_branch` succeeds, the existing re-read of live status (`:541`)
replaces `live_head`. Any memoized revision is discarded, and the next revision is
pinned lazily against the new head.

```
execute(node)
  │ get_live_status ──► head A ──► [gate: valid 40-hex?] ──no──► pending "missing head"
  │                                   │ yes
  │ stale? ──yes──► refresh_branch ──► get_live_status ──► head R (A := R, drop memo)
  │ security / can_merge / comments gates
  │ stored verdict? ── verdict_currency(binding, A, lazy pin(A)) ── current|rebased ──► predicate
  │                                                      └ stale ─┐
  │ fresh: rev := pin_revision(pr, A) ──None──► pending "revision unavailable"
  │        vendor_review(diff_command="git diff rev.mb rev.head", files from rev)
  │        head_moved? ──yes──► pending HEAD_MOVED_REASON
  │        bind(review, revision=rev) ─► predicate(live_head_sha=A, live_revision=rev)
  └ merge(pr, strategy, A)  # --match-head-commit A
```

*Alternative:* run the gate inside `refresh_branch`. Rejected: `refresh_branch` is a
`merge_pr` helper shared with the interactive path, and the gate is execution's
responsibility.

### D7: Vendors get the pinned diff command through the existing seam

`build_review_prompt` already accepts `diff_command`, and the review-queue worker
uses it. `vendor_review.review_pr` gains an optional `revision: PinnedRevision`
parameter:

- When a revision is given:
  - `diff_command = f"git diff {revision.merge_base_sha} {revision.head_sha}"`;
  - the prompt's file list comes from `git diff --name-only` over the same pair;
  - the size for eligibility comes from `git diff --numstat` over the same pair.
- When no revision is given (standalone CLI use), it keeps today's behaviour.

Vendor CLIs run with `cwd=Path.cwd()`, the repository checkout. Worktrees share one
object store, so the objects fetched in D2 are visible to them.

The `head_after` endpoint comparison stays. It no longer protects *what* was
reviewed, since the diff is pinned. It now protects *which head the review gets
bound to*.

### D8: All identities per commit, vendor co-authors by name or noreply address

`_identity_from_commit` returns `list[tuple[vendor, session_id | None]]`:

1. Every `*-Session:` line whose prefix is in `_SESSION_TRAILER_VENDOR` contributes
   `(vendor, session)`.
2. Every `Co-Authored-By: <name> <email>` line is matched against the co-author table
   below. A match contributes `(vendor, None)`, unless step 1 already produced that
   vendor for the same commit.
3. Lines matching nothing contribute nothing (a human co-author).

| Vendor lane | Name matches (case-insensitive, word start) | Email matches |
|---|---|---|
| `claude_code` | `Claude` | `@anthropic.com` |
| `codex` | `Codex`, `OpenAI` | `@openai.com` |
| `grok` | `Grok`, `xAI` | `@x.ai` |
| `gemini` | `Gemini` | — (google.com is too broad) |
| `antigravity` | `Antigravity` | — |
| `pi` | `Pi` (whole word only) | — |

`derive_author` keeps its output shape. `vendor`/`session_id` are the last identity
seen, for display. `authors` holds every identity, de-duplicated in commit order. The
dispatch exclusion set is `{claude_code} ∪ {a.vendor for a in authors}`.

`pi` is excluded and rejected by vendor. Its family comes only from a reviewer's model
id, because `shared/model_independence.VENDOR_FAMILY` leaves it out on purpose. No
change is made to that module.

*Alternative:* treat every `Co-Authored-By` as an agent of unknown vendor. Rejected at
discovery: it would block every human pair-programmed PR.

### Fitness Functions

| NFR (from proposal.md) | Verifying check | Status |
|------------------------|-----------------|--------|
| Correctness: 0 bindings whose patch-id is not that of `git diff mb head` | New `test_pinned_revision_race.py`: a fake PR whose head advances on **every** read; asserts each stored binding and evidence record equals `pin_revision(head)` recomputed | new |
| Resilience: fail closed on fetch, merge-base, or patch-id failure | New unit tests per failing git step → `None` → pending with a named reason; no `bind`, no `rebased` | new |
| Performance: ≤ 5 s p95 added per node | Manual timing of `pin_revision` on this repo during validate-feature (10 runs, warm store) | deferred to validate-feature: a network-bound metric that is unsafe to assert in CI |
| Compatibility: legacy records `current`/`stale`, never `rebased` | New currency tests over a record without `merge_base_sha`, with equal and differing heads and equal patch-ids | new |
| Operability: never checks out, commits, or pushes | Extend the existing no-checkout guard in `test_execute_plan.py` to scan `pin_revision`'s git argv as well | existing, extended |

## Alternatives Considered

The approach-level alternatives (call-site fix, compare API) are in `proposal.md`.
Each decision above records its own rejected alternative.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| A fetch adds latency and a network dependency to every reviewed node | Lazy: no fetch on an unchanged head with a current verdict, or on the waiver or cheap path |
| `refs/merge-pr/pin/*` refs accumulate | One ref per PR, overwritten on each pin (`+` refspec); `merge_pr` deletes it after merge or close. A leaked ref costs only reachable objects |
| A vendor CLI that ignores the prompt and runs `gh pr diff` anyway | Out of the kernel's control. The binding still names the pinned revision, and a later reviewer prompt audit could detect this. Noted, not fixed here |
| Co-author name matching misfires (a human named "Pi Chen") | `Pi` matches only as the whole display name (`^Pi$`), not as a prefix. A false positive only excludes a reviewer, so it fails safe |
| Legacy evidence with an unchanged head is still trusted although its patch-id may be wrong | That patch-id is never used on the `current` branch; D4 |

## Migration Plan

- No data migration. New records gain `merge_base_sha`. Old records are read under D4.
- `add-orchestrator-adjudication-review-gate/design.md` D5's coordination note is
  updated to `verdict_currency(binding, live_head_sha, live_revision)` in the same PR.
- Rollback: revert the PR. The reverted code ignores `merge_base_sha` and the
  `refs/merge-pr/pin/*` refs. It would again trust unpinned patch-ids.
