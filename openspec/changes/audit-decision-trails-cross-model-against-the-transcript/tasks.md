# Tasks: Audit decision trails cross-model against the transcript

> Change ID: `audit-decision-trails-cross-model-against-the-transcript`

## 1. Shared cross-family rule

- [x] 1.1 Add `skills/shared/model_independence.py` (`model_family`, `check_independence`, `vendor_for_harness`, `archetype_tier`, `resolve_tier_identity`, `pick_cross_family_provider`)
- [x] 1.2 Make `merge-pull-requests/scripts/verdict_binding.family_of` delegate to it; keep `test_verdict_binding.py` green
- [x] 1.3 Tests: `skills/shared/tests/test_model_independence.py`, including a guard that no roster model id is hardcoded

## 2. Schema (all additions optional)

- [x] 2.1 Add the auditor identity and independence fields, `transcript`, `trail_findings`, and entry `evidence` with the pointer pattern
- [x] 2.2 Keep the three schema copies identical (install_assets, `openspec/schemas`, the change's `contracts/`)
- [x] 2.3 Tests in `test_schema.py`: old documents still validate, free-text evidence is rejected, the independence enum is closed

## 3. Driver

- [x] 3.1 `assess_auditor()`: refuse, degraded, unverified or cross-family; auditor model resolved from its tier
- [x] 3.2 `filter_resolvable_evidence()` and `EvidenceResolver` in `choices_ledger.py`; wire them into `run_audit`
- [x] 3.3 `transcript_trail.py`: normalized JSONL and harness-adapter loading, decision extraction with sanitizing, `compare_trail()`
- [x] 3.4 `collect_evidence.py`: transcript fields in the bundle; parse the trail from the full session-log
- [x] 3.5 `auditor_selection.py` CLI
- [x] 3.6 `render_attention()`: the closing `## Attention` section, and Evidence blocks per entry
- [x] 3.7 CLI flags for author and auditor identity and transcript sources; exit code stays 0

## 4. Tests

- [x] 4.1 `skills/tests/audit-choices/test_cross_model_trail.py`, with synthetic fixtures only, covering acceptance outcomes 1–4

## 5. Docs

- [x] 5.1 `audit-choices` SKILL.md: Cross-Family Auditor section, evidence pointers, transcript inputs, Attention, Red Flags, Verification
- [x] 5.2 `session-log` SKILL.md: stated decisions must be recorded (missing-from-trail)
- [x] 5.3 `choices.md` template (both copies): Evidence and Attention sections
