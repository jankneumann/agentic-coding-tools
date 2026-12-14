---
name: prototype-feature
description: Dispatch N parallel variant agents to produce competing working skeletons from an approved proposal, score them via cheap validation phases, and capture human pick-and-choose feedback for convergence-aware refinement
category: Git Workflow
tags: [openspec, prototyping, divergence, parallel, planning]
triggers:
  - "prototype feature"
  - "prototype this"
  - "dispatch variants"
  - "prototype-feature"
---

# Prototype Feature

Dispatch N parallel variant agents (default 3) that each produce a working skeleton from an already-approved OpenSpec proposal, score the skeletons via cheap `/validate-feature` phases, and capture per-aspect human pick-and-choose feedback so `/iterate-on-plan --prototype-context` can synthesize the best combination back into `design.md` and `tasks.md`.

This skill is the **divergence stage on the generation side of the approval gate** — the same way `/parallel-review-plan` and `/parallel-review-implementation` apply divergence to review.

## Arguments

`$ARGUMENTS` — `<change-id>` (required) plus optional flags:

- `--variants N` — number of competing skeletons to dispatch. Default `3`. Bounded `2 ≤ N ≤ 6`. Out-of-range values fail fast.
- `--angles "a,b,c"` — comma-separated angle prompts (default `simplest,extensible,pragmatic` per D5). The count of angles MUST equal `--variants` exactly. When `--variants ≠ 3` and `--angles` is omitted, the skill fails fast (silent guessing of fewer-than-3 angles is ambiguous).
- `--held-out-checks <file>` — a JSON list of `{id, description, command}` checks (command is an argv list, run without a shell). The file must live outside the repository (step 3a refuses one inside it). The set is sealed outside every worktree before dispatch, never shown to a variant, and scored only after every variant has finished (step 5b). Omitted → the arena record carries `held_out: null`.
- `--judge` — enable the optional cross-family judge (step 6b). Its model family is resolved from `archetypes.yaml` tiers and must differ from every variant's under the shared `model_independence` rule; its recommendation is advisory and recorded beside the human pick. Off by default.
- `--divergence-threshold F` — mean pairwise Jaccard distance of the variants' changed paths above which convergence emits `convergence.reframe`. Default `0.7`; must be in `[0, 1]`.

## Arena Discipline

The variants compete under arena rules (change `apply-arena-discipline-to-prototype-feature`):

- **Hidden rubric** — the variant prompt is rendered by `render_variant_prompt`, which refuses any text that names how variants are judged. Scoring itself is unchanged (step 5).
- **Held-out checks** — sealed before dispatch, verified unseen, scored after all variants are terminal.
- **The pick stays human** — an optional judge from a different model family recommends; the operator decides. The judge's verdict is withheld until the human pick is recorded.
- **Bounded grafting** — one winner plus at most **two** parts from non-winning variants (`MAX_GRAFTS = 2`), enforced in `synthesize_variants` and re-checked before the findings file is written.
- **Divergence** — a breach of `--divergence-threshold` emits a `convergence.reframe` finding that `/iterate-on-plan --prototype-context` consumes.

## Prerequisites

- Approved OpenSpec proposal at `openspec/changes/<change-id>/` (proposal.md + design.md + specs/ + tasks.md). The skill never auto-triggers — it's only invoked explicitly by the operator or via `/iterate-on-plan`'s advisory `workflow.prototype-recommended` finding.
- Worktree infrastructure (`<skill-base-dir>/../worktree/scripts/worktree.py`) supports `--branch-prefix prototype` (added by wp-worktree).
- VariantDescriptor schema and `synthesize_variants()` are available in `<skill-base-dir>/../parallel-infrastructure/scripts/variant_descriptor.py`.

## Coordinator Integration (Optional)

Use `docs/coordination-detection-template.md` as the shared detection preamble. When `CAN_QUEUE_WORK=true`, the skill emits per-variant work items so other operators can observe progress. Without coordinator the dispatch is direct via Task() agents.

## Steps

### 1. Validate inputs and resolve plan

Call `dispatch_variants.plan_variants(change_id, variants, angles)`. The function enforces D2 (count bounds) and D5 (angle-count matching). On `VariantPlanError`, abort before any worktree creation — no partial state should leak.

```python
from dispatch_variants import plan_variants
plan = plan_variants(
    change_id=CHANGE_ID,
    variants=int(args.variants or 3),
    angles=args.angles.split(",") if args.angles else None,
)
```

The returned `VariantPlan` carries a `VariantSpec(variant_id, angle, branch, worktree_relpath)` per variant — every downstream step consumes this structure.

**Spec scenarios covered**: `PrototypeFeatureSkill.default-variant-dispatch`, `custom-variant-count-and-angles`, `variant-count-out-of-bounds`.

### 2. Resolve vendor diversity policy (best-effort, never hard-block)

Query `vendor_health.check_all_vendors()`. Sort the healthy vendors by their order in the report (which the report itself sorts by health). Pass them to `dispatch_variants.resolve_vendor_assignment(plan, available_vendors)`.

```python
from vendor_health import check_all_vendors
from dispatch_variants import resolve_vendor_assignment

report = check_all_vendors()
healthy = [v.agent_id for v in report.vendors if v.healthy]
assignment = resolve_vendor_assignment(plan, healthy)
```

Per D3:
- ≥ N distinct healthy vendors → one variant per vendor; `assignment.fallback == False`.
- 1 ≤ distinct < N → all variants share the most-available vendor; `assignment.fallback == True`. Inject temperature + seed variation in the per-variant prompts so style still diverges.
- 0 vendors → `VariantPlanError`. Operator must wait for at least one vendor to recover.

`assignment.per_variant` (variant_id → vendor) and `assignment.fallback` are persisted onto each VariantDescriptor in step 5.

**Spec scenarios covered**: `VendorDiversityPolicy.sufficient`, `insufficient`, `recorded`.

### 3. Set up isolated worktrees (one per variant)

For each `VariantSpec`, call `worktree.py setup` with the new prototype prefix:

```bash
python3 "<skill-base-dir>/../worktree/scripts/worktree.py" setup "${CHANGE_ID}" \
  --agent-id "${VARIANT_ID}" \
  --branch-prefix prototype \
  --no-bootstrap
```

This produces (per wp-worktree):
- Branch: `prototype/<change-id>/v<n>` (note `/` separator, not `--`)
- Worktree: `.git-worktrees/<change-id>/v<n>/`
- Auto-pinned in the registry so the 24h GC timer can't reclaim it before `/cleanup-feature` runs

Variant agents NEVER write to the feature branch or to each other's branches — the worktree boundary enforces isolation.

**Spec scenarios covered**: `PrototypeFeatureSkill.isolated-worktree-per-variant`.

### 3a. Seal the held-out check set (only with `--held-out-checks`)

Seal the checks in the shared git directory — inside no worktree, so no variant branch can commit or diff it — before anything is dispatched:

```python
import subprocess
from pathlib import Path
from held_out import assert_source_outside_repo, load_checks, seal_check_set

common = Path(subprocess.check_output(["git", "rev-parse", "--git-common-dir"], text=True).strip())
SEALED = None
if args.held_out_checks:
    assert_source_outside_repo(Path(args.held_out_checks), Path.cwd())
    SEALED = seal_check_set(
        load_checks(Path(args.held_out_checks)),
        common.resolve() / "prototype-holdout" / CHANGE_ID,
    )
```

The `--held-out-checks` file itself must live outside the repository: a file in any working tree of this repository is (once tracked) already checked out in every variant worktree, so sealing a copy cannot hide it. `assert_source_outside_repo` raises `HeldOutLeak` for such a file; move it outside the repository and re-run. `seal_check_set` refuses an empty set or duplicate ids and records the `checks.json` digest. Do not paste the checks, their ids or the holdout path into any prompt, message or file a variant can read.

### 4. Dispatch variant agents in parallel

Render every variant prompt with `render_variant_prompt` — never inline a prompt here. The renderer states the angle, the context, the goal and the constraints, and raises `RubricLeak` if the text (including operator `--angles` text or the single-vendor style nudge) names how variants are judged. When a check set was sealed in step 3a, `verify_unseen` runs on the rendered prompts and worktree paths before the first dispatch and raises `HeldOutLeak` on any exposure.

```python
import yaml
from dispatch_variants import render_variant_prompt
from held_out import verify_unseen

defaults = yaml.safe_load(Path("<skill-base-dir>/angles.yaml").read_text())["defaults"]
ANGLE_PROMPTS = {a["id"]: a["prompt"] for a in defaults}

prompts = {
    spec.variant_id: render_variant_prompt(
        spec,
        CHANGE_ID,
        ANGLE_PROMPTS.get(spec.angle, spec.angle),
        variation=style_nudges.get(spec.variant_id) if assignment.fallback else None,
    )
    for spec in plan.variants
}
if SEALED is not None:
    verify_unseen(SEALED, prompts, [Path(spec.worktree_relpath) for spec in plan.variants])
```

Then dispatch one Task() agent per variant, rooted in its worktree, passing the rendered prompt unchanged:

```
Task(
  subagent_type="general-purpose",
  description=f"Variant {variant_id}: {angle} angle",
  prompt=prompts[variant_id],
  run_in_background=True,
)
```

Wait for all N agents to complete (or report failure) and record each variant's status as `finished` or `failed`. Failures are recorded, not raised — D7 says even a partially-failed dispatch should still feed pick-and-choose with the surviving variants.

### 5. Score each variant via /validate-feature smoke + spec

Per D6, scoring uses existing validation phases. For each variant:

```bash
cd .git-worktrees/${CHANGE_ID}/${VARIANT_ID}
/validate-feature ${CHANGE_ID} --phase smoke,spec
```

Capture the per-phase `pass`/`fail` and the `covered`/`total`/`missing` numbers. A failed smoke phase IS a valid scoring outcome — record it and continue.

**Spec scenarios covered**: `VariantScoring.smoke-and-spec`, `skeleton-fails-to-deploy`.

### 5b. Score the held-out checks (only when a set was sealed)

Only after **every** variant is terminal (`finished` or `failed`):

```python
from held_out import score_held_out, held_out_record

scored = score_held_out(
    SEALED,
    variant_status,                       # {variant_id: "finished" | "failed"}
    {spec.variant_id: Path(spec.worktree_relpath) for spec in plan.variants},
)
HELD_OUT = held_out_record(SEALED, scored)
```

`score_held_out` raises `HeldOutOrderError` if any variant is still running and `HeldOutTampered` if `checks.json` changed since sealing. A failed variant scores `0/total` without running anything. Each variant's `{passed, total, failed}` goes onto its descriptor (`held_out=`) in step 7.

### 5c. Collect changed paths for the divergence check

```python
from collect_outcomes import changed_paths

paths_by_variant = {
    spec.variant_id: changed_paths(spec.branch, "main") for spec in plan.variants
}
```

### 6. Gather human pick-and-choose feedback

Per D7, present the four-aspect choice via `AskUserQuestion` with `multiSelect=true`:

```
AskUserQuestion(
  questions=[
    {
      "question": "Which variants' data model should carry forward?",
      "options": [{"label": v.variant_id, ...} for v in plan.variants]
                + [{"label": "rewrite", ...}],
      "multiSelect": True,
      "header": "data_model",
    },
    # ... same shape for api / tests / layout ...
  ]
)
```

Convert the operator's selections into a `human_picks` dict per variant:

```python
human_picks = {
  "data_model": variant_id in selected_for_data_model,
  "api":        variant_id in selected_for_api,
  "tests":      variant_id in selected_for_tests,
  "layout":     variant_id in selected_for_layout,
}
```

Optionally collect a free-form `synthesis_hint` per variant (e.g. "prefer v1 data model but steal v3 test naming") — this carries forward into `synthesis_notes` in the synthesis plan.

Then ask for the **winner** (one variant id, the base the plan converges on) and up to **two** named grafts from non-winning variants (`{variant_id, part}`; a part may be an aspect name or a short named piece such as `retry policy`). Non-winner aspect picks above count toward the same cap. Record it as:

```python
HUMAN_PICK = {"winner": winner_id, "grafts": named_grafts, "picked_by": "human"}
```

If the selection takes more than two parts from non-winners, `build_arena_record` raises `GraftLimitExceeded` in step 7 before anything is written; re-ask the operator to pick a different winner or drop grafts.

**Spec scenarios covered**: `PrototypeFindingsArtifact.human-pick-and-choose`.

### 6b. Cross-family judge (only with `--judge`)

```python
from judge import variant_identity, select_judge, render_judge_prompt, parse_judge_verdict, judge_record

identities = [variant_identity(assignment.per_variant[s.variant_id]) for s in plan.variants]
selection = select_judge(identities, available=healthy)
verdict = None
if selection["status"] == "selected":
    reply = dispatch_to(selection["vendor"], selection["model"],
                        render_judge_prompt(CHANGE_ID, [s.variant_id for s in plan.variants]))
    verdict = parse_judge_verdict(reply, [s.variant_id for s in plan.variants])
JUDGE = judge_record(selection, verdict)
```

- The judge's model is resolved from `archetypes.yaml` tiers (`reviewer` archetype) and its family must differ from every variant's (`shared/model_independence.py`). When no independent judge is available — or a variant's family cannot be determined — the judge does not run and the record says `unavailable` with the reason. Never substitute a same-family judge.
- Run the judge after step 6's pick is recorded, or keep its verdict hidden from the operator until then. The verdict never changes `HUMAN_PICK`.
- Without `--judge`, `JUDGE = None` and the record says `disabled`.

### 7. Build descriptors and write prototype-findings.md

For each variant, assemble the descriptor and persist:

```python
from collect_outcomes import build_descriptor, write_findings_file

descriptors = [
    build_descriptor(
        variant_id=spec.variant_id,
        angle=spec.angle,
        vendor=assignment.per_variant[spec.variant_id],
        change_id=CHANGE_ID,
        scoring=scoring_results[spec.variant_id],
        human_picks=human_picks_by_variant[spec.variant_id],
        vendor_fallback=assignment.fallback,
        synthesis_hint=hints_by_variant.get(spec.variant_id),
        model=variant_identity(assignment.per_variant[spec.variant_id])["model"],
        held_out=scored["results"].get(spec.variant_id) if SEALED else None,
    )
    for spec in plan.variants
]
arena = build_arena_record(
    descriptors=descriptors,
    human_pick=HUMAN_PICK,
    changed_paths_by_variant=paths_by_variant,
    held_out=HELD_OUT if SEALED else None,
    judge=JUDGE,
    divergence_threshold=float(args.divergence_threshold or 0.7),
)
write_findings_file(
    change_dir=Path("openspec/changes") / CHANGE_ID,
    descriptors=descriptors,
    arena=arena,
)
```

(`build_arena_record` comes from `collect_outcomes`; `variant_identity` from `judge`.)

The output file `openspec/changes/<change-id>/prototype-findings.md` carries:
- A human-readable section per variant (angle, vendor, branch, scores, picks)
- A fenced JSON block per variant conforming to `contracts/schemas/variant-descriptor.schema.json` for machine consumption by `/iterate-on-plan --prototype-context`
- A `## Selection` section: a two-column table — **Human pick (decides)** and **Judge recommendation (advisory)** — the divergence score against its threshold, held-out results, and a fenced JSON arena record (`"record": "arena"`, `contracts/schemas/arena-record.schema.json`)

**Spec scenarios covered**: `PrototypeFindingsArtifact.findings-artifact-produced`.

### 8. Hand off to convergence

Print the next-step pointer:

```
Next: /iterate-on-plan <change-id> --prototype-context <change-id>
```

`/iterate-on-plan --prototype-context` reads `prototype-findings.md`, loads each variant's branch diff against `main`, and emits `convergence.*` findings to refine `design.md` and `tasks.md` before `/implement-feature` runs. With an arena record it re-checks the graft cap (fail closed), sources aspects from the human winner, emits `convergence.graft-<vid>-<part>` per named graft, and emits `convergence.reframe` when divergence exceeds the threshold; a legacy file without one gets a low `convergence.arena-unrecorded` finding.

The `prototype/<change-id>/v*` branches and worktrees are kept (auto-pinned) until `/cleanup-feature` deletes them as part of feature cleanup (per D4).

## Outputs

- `openspec/changes/<change-id>/prototype-findings.md` — single source of truth for variant outcomes, human picks and the arena record
- `$(git rev-parse --git-common-dir)/prototype-holdout/<change-id>/checks.json` — the sealed held-out set (only with `--held-out-checks`; outside every worktree)
- `prototype/<change-id>/v<n>` branches (one per variant)
- `.git-worktrees/<change-id>/v<n>/` worktrees (auto-pinned, kept for `/cleanup-feature`)

## Failure Modes

- **Bad inputs (count out of bounds, angle-count mismatch)** → `VariantPlanError` before any worktree creation.
- **Zero vendors available** → fail fast; never silently dispatch to nothing.
- **One variant fails to commit a skeleton** → recorded with `automated_scores.smoke.pass=False` and excluded from `assignment.per_variant` rendering, but the surviving variants still proceed to scoring + human pick-and-choose. Synthesis runs on whoever made it.
- **Operator declines pick-and-choose** → no findings file is written; existing prototype branches remain (cleanup will remove them at feature close).
- **Variant prompt names the rubric** (e.g. an `--angles` value mentioning how variants are judged) → `RubricLeak` before any dispatch.
- **Held-out set exposed** (in a prompt, inside a variant worktree, or a `--held-out-checks` file inside the repository) → `HeldOutLeak` before any dispatch. **Scored too early** → `HeldOutOrderError`. **Changed after sealing** → `HeldOutTampered`; no held-out results are recorded.
- **More than two grafts** → `GraftLimitExceeded`; nothing is written. A hand-edited findings file with excess grafts fails closed in `/iterate-on-plan --prototype-context`.
- **No independent judge available** → judge recorded as `unavailable` with the reason; the run continues on the human pick alone. A malformed judge reply is recorded as `invalid`, never raised.
- **Non-human pick** (`picked_by` other than `human`) → `ValueError`; the judge can never be the one that picks.
