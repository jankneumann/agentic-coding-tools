---
deployable: false
---

# Audit decision trails cross-model against the transcript

> Parent roadmap: `verification-enforcement-discipline` (item `ri-08`)
> Change ID: `audit-decision-trails-cross-model-against-the-transcript`
> Effort: L
> Depends on: `ri-01` (author/verdict identity binding)

## Why

Today `audit-choices` audits a change's decision trail only against the diff. It never compares the trail with what was said in the session, and nothing stops the auditor from running in the same model family as the author. That second read shares the author's blind spots, which defeats the point of an independent audit. Its evidence is also unconstrained prose, so the reader cannot check a verdict against anything.

## What Changes

- **One shared cross-family rule.** `skills/shared/model_independence.py` holds `model_family()`, `check_independence()`, `resolve_tier_identity()` and `pick_cross_family_provider()`. `merge-pull-requests/scripts/verdict_binding.py` (ri-01) now delegates its family lookup to it, so ri-01, this item, and ri-10 use one rule.
- **Independence enforced by the driver.** `run_audit.py` refuses a same-family audit and writes nothing. The exception is an audit declared as `inline-fallback` with a degraded reason, which is recorded as `independence: degraded`. An audit whose families cannot be determined is recorded as `unverified`. The auditor model is resolved from the `archetypes.yaml` tier of its archetype, never from a constant.
- **Auditor selection.** The new `audit-choices/scripts/auditor_selection.py` picks the first roster provider outside the author's family. When it finds none, it returns a degraded inline-fallback recommendation with the reason.
- **Resolvable evidence.** Ledger entries may carry `evidence` pointers (`transcript:<event-id>`, `commit:<sha>`, `file:<path>:<line>`). The schema rejects free text. The driver drops entries whose pointers do not resolve.
- **Transcript comparison.** The new `audit-choices/scripts/transcript_trail.py` loads a normalized transcript, or a raw harness session through its `collect-transcripts` adapter. It extracts the decisions the session stated and records `missing-from-trail` / `missing-from-transcript` findings.
- **Attention section.** `choices.md` always ends with `## Attention`. It names the reviewer and its independence, the transcript that was compared, the entries to read first, and the trail findings.
- **Optional schema additions** to `decision-choices.schema.json`:
  - auditor identity and independence fields
  - `transcript`
  - `trail_findings`
  - entry `evidence`
- **Docs.**
  - The `audit-choices` SKILL.md gains the Cross-Family Auditor section and the evidence and transcript inputs.
  - The `session-log` SKILL.md now states that stated decisions must be recorded.
  - The `choices.md` template gains the new sections.

## Out of Scope

- The anti-planning stance
- Editor-specific model slugs
- Autonomy defaults that bypass gates
- Correction mining
- A standalone `/why` skill

## Acceptance Outcomes

1. An audit whose auditor vendor equals the author vendor is refused, or is recorded as a degraded inline-fallback with the reason. It is never silently accepted.
2. A validator rejects any ledger entry whose evidence is free text rather than a resolvable transcript event id, commit SHA or file:line pointer.
3. Given a fixture transcript containing a decision absent from the session-log, the audit reports it as a missing-from-trail finding.
4. The rendered ledger ends with an Attention section that names the reviewer model and lists the entries to read first. The auditor model comes from the archetypes.yaml tiers, with no hardcoded model ids. Every decision-choices schema addition is optional.

## Impact

- Capability: `skill-workflow` (choices audit requirements).
- Code:
  - `skills/shared/model_independence.py` (new)
  - `skills/audit-choices/scripts/` (`run_audit.py`, `choices_ledger.py`, `collect_evidence.py`, plus the new `transcript_trail.py` and `auditor_selection.py`)
  - `skills/merge-pull-requests/scripts/verdict_binding.py`
- Contract: `decision-choices.schema.json` (three copies, kept identical).
- Compatibility:
  - Ledgers written before this change still validate.
  - Callers that pass no auditor identity still get a ledger, now marked `unverified`.
