# Contracts: version-merge-evidence-records

No new contract sub-types apply to this change:

- **OpenAPI:** none. Both writers are local CLIs.
- **Database:** none. The records live in `merge-plan.json` and `loop-state.json`.
- **Events:** none. Merge events are unchanged.

These are the interface changes the change does make, and where each is pinned:

| Interface | Normative source | Pinned by |
|---|---|---|
| Record shape `{schema_version: 2, versions: [v0, {head_sha, merge_base_sha, patch_id, bound_at, link{from, relation, checked_at}}…]}`; a v1 dict is read as `[v0]` | design D1; spec "Versioned Merge Evidence Records" | `scripts/tests/test_record_chain.py` |
| `record_chain.as_chain / authorized / latest / heads / validate_chain / append_rebased(record, revision, *, now)` | design D3, D4 | same |
| `verdict_currency` validates the chain first and classifies `versions[0]` | design D2; spec "Verdict Binding and Currency" | `scripts/tests/test_verdict_binding.py` |
| `loop_state_io.locked_update(path, mutate)`; lock at `<path>.lock`, which is a bookkeeping path | design D5 | `skills/tests/merge-pull-requests/test_loop_state_io.py` |
| `_verified_head_check` result gains `appended`, `chain_length`; a failed write refuses the merge | design D6; spec "Verified-Head Merge Refusal" | `skills/tests/merge-pull-requests/test_verified_head_merge.py` |
| Gate context gains `verified_merge_base_sha`; evidence gains `merge_base_sha` (additive) | design D8; spec "Gate.MERGE Verified-Head Evidence" | `skills/tests/autopilot/test_merge_evidence_gate.py` |

The merge-plan JSON Schema is not edited: `vendor_verdict` stays
`additionalProperties: true`, and the binding's shape is checked by
`verdict_binding.validate_binding`. `LOOP_STATE_SCHEMA_VERSION` is not bumped: the
`goal_gate.evidence` field is free-form, and readers accept both record versions.
