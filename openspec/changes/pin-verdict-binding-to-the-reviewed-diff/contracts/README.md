# Contracts: pin-verdict-binding-to-the-reviewed-diff

No new contract sub-types apply to this change:

- **OpenAPI:** none. The merge path is a set of local CLIs with no HTTP surface.
- **Database:** none.
- **Events:** none. Merge events are unchanged.

These are the interface changes the change does make, and where each is pinned:

| Interface | Normative source | Pinned by |
|---|---|---|
| `PinnedRevision(head_sha, merge_base_sha, patch_id)` and `pin_revision(pr, head_sha, *, base_ref, exclude=())` | design D1, D2; spec "Pinned Review Revision" | `scripts/tests/test_pinned_revision.py` |
| Verdict binding gains optional `merge_base_sha` (40-hex); absent means legacy, never `rebased` | design D3, D4; spec "Verdict Binding and Currency" | `scripts/tests/test_verdict_binding.py` (`validate_binding`, currency) |
| `bind(review, *, revision, author, now)`, `verdict_currency(binding, live_head_sha, live_revision)`, `vendor_review_block_reason(..., live_head_sha, live_revision)`, `check_evidence(evidence, live_head_sha, live_revision)` | design D3 | same, plus `skills/tests/merge-pull-requests/test_merge_evidence.py` |
| `head_evidence` output gains `merge_base_sha` (additive) | design D2 | `skills/tests/merge-pull-requests/test_merge_evidence.py` |
| `vendor_review.review_pr(..., revision=None)` prompt diff command | design D7; spec "Head-Pinned Merge" | `skills/tests/merge-pull-requests/test_vendor_review_prompt.py` |

The merge-plan JSON Schema is not edited: `vendor_verdict` stays
`additionalProperties: true`, and the binding's shape is checked by
`verdict_binding.validate_binding`. That follows the precedent set by
`bind-merge-verdicts-to-head-sha-and-patch-id`.
