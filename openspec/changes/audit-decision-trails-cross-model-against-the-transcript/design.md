# Design: Audit decision trails cross-model against the transcript

## Context

`audit-choices` (read-only, never blocking: D6, D7) persists candidate entries that an auditor sub-agent returns. It checks those entries against the diff and the session-log. ri-01 added an author/verdict identity binding in `merge-pull-requests/scripts/verdict_binding.py`, which has its own model-family table. This item extends the audit in two directions:

- across model families, so the auditor cannot share the author's blind spots;
- across the session transcript, so a decision stated in the session but never recorded is visible.

## Decisions

### D1. One cross-family rule in `skills/shared/model_independence.py`

The family tables and `check_independence()` live in `skills/shared/`. `verdict_binding.family_of()` delegates to `model_family()` there. Each verdict is one of:

- `independent`: both families are known and they differ;
- `same_family`: both families are known and equal, or the vendors are equal when a family is unknown;
- `unknown`: the family cannot be decided.

ri-10 calls the same function.

Keeping the tables in `skills/shared/` also keeps vendor-family names out of `audit-choices/scripts/`. That skill's Verification step greps those scripts for vendor names and requires the grep to find nothing.

Behaviour change in `verdict_binding`: a `pi` vendor with an OpenRouter `org/model` slug now resolves to that org's family. Before this change it resolved to no family. The result is more precise and is never more permissive. `pi` and `local` remain absent from the vendor-family table, because each can serve several families.

### D2. Refuse, or record as degraded, or record as unverified; never accept silently

`run_audit.assess_auditor()` runs before any evidence is read or any file is written.

| Case | Outcome |
|---|---|
| Same family, any dispatch mode other than inline fallback | Refusal: `ok=False`, `refused=True`, nothing written. The CLI prints the `WARNING` line and exits 0, so D6 holds and iterate-on-implementation Step 11.5 treats it as a skip. |
| Same family, `inline-fallback` with a `degraded_reason` | Written with `independence: degraded`. A declared degradation is a reported state rather than a hidden one, which matches the repository rule that a fallback is never silent. |
| Unknown family, or missing identity | Written with `independence: unverified` and the reason. |

Legacy callers that pass no identity still get a ledger, but it is never labelled cross-family.

### D3. Auditor model resolved from roster tiers; default archetype `reviewer`

`assess_auditor()` and `auditor_selection.select_auditor()` read the tier from the archetype in `archetypes.yaml` (default `reviewer`). They then resolve the provider's model for that tier through `archetype_roster.resolve_tier_for_provider()`. `pick_cross_family_provider()` walks the providers in `model_aliases` order. It skips `local` because `local` is not a review lane. It returns `None` rather than guess.

A test reads every model id in the real roster and asserts that none of them appears in `model_independence.py` or in the `audit-choices` scripts.

### D4. Evidence pointers: pattern in the schema, resolution in the driver

The schema pattern `^(transcript:\S+|commit:[0-9a-f]{7,40}|file:[^\s:]+:[1-9][0-9]*)$` rejects free text structurally. The schema cannot know what exists in the repository, so `choices_ledger.filter_resolvable_evidence()` resolves each pointer against the audited range, file line counts at head (`git show <head>:<path>`), and the transcript's event ids. Any failure drops the whole entry, the same posture as hallucinated provenance (D7).

`evidence` is optional. An entry without it is unchanged. An empty list is dropped, because an entry that claims evidence and lists none is an error.

### D5. Transcript comparison is lexical and deterministic

`transcript_trail.extract_decisions()` scans assistant text for explicit decision markers such as "decided to", "going with", "chose" and "Decision:". The text passes through the session-log sanitizer first, so secrets never reach the ledger. A transcript decision matches a trail bullet when the two share keywords: the overlap divided by the size of the smaller keyword set must be at least 0.5. The reverse check asks whether any user or assistant text covers a trail decision.

This is a deterministic floor, not a semantic judgement. The auditor sub-agent also sees `transcript_decisions` in its evidence bundle and can cite `transcript:` pointers.

The trail is now parsed from the full `session-log.md`, not the 20,000-character prompt excerpt, so late phases are not missed.

### D6. Transcript sources

The comparison accepts two sources:

- normalized-event JSONL (`--transcript`);
- a raw harness session through the `collect-transcripts` adapter whose `HARNESS_ID` matches (`--transcript-harness` / `--transcript-session` / `--transcript-base-dir`).

The adapter is imported lazily, and the harness name is validated against `[a-z0-9_]+`. When no author identity is supplied, it is inferred from the transcript harness through `vendor_for_harness()`. A transcript that was requested but cannot be read fails the run with nothing written: a requested comparison that did not run must not look like "no findings".

### D7. Attention section rendered last, with bold labels

`render_attention()` always appends `## Attention`, even for an empty ledger. Inside it, "Read these first" and "Decision trail vs transcript" are bold labels rather than `###` headings, because the existing renderer tests enumerate `###` headings as entries. "Read these first" lists up to five `needs-user`, `unsound` or low-confidence entries, in ranked order.

### D8. All schema additions optional; three copies kept identical

The schema copies at `skills/audit-choices/install_assets/...`, `openspec/schemas/...` and this change's `contracts/` are kept byte-identical. Every new property is optional, and a test proves that a pre-change document still validates.

## Alternatives Considered

- **A new skill.** Rejected: the scope asked to tighten `audit-choices` and `session-log`.
- **Keep a second family table in audit-choices.** Rejected: two tables would drift apart, and the vendor-name grep would fail.
- **LLM-based transcript matching inside the driver.** Rejected: the driver imports no model SDK (the host-assisted invariant). Semantic judgement belongs to the dispatched auditor.

## Risks

- Lexical matching can miss a paraphrased decision, or match a loosely related one. Findings are advisory (D6) and the auditor sees the same transcript decisions.
- A roster without a cross-family provider degrades every audit. This is reported in the ledger, not hidden.
