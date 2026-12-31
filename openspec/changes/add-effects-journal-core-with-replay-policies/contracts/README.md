# Contracts — add-effects-journal-core-with-replay-policies

| Contract type | Applies | Artifact |
| --- | --- | --- |
| OpenAPI | No | This change adds no HTTP surface. The journal is a file; the coordinator is not involved. |
| Database | No | No table or migration. A coordinator projection is out of scope (design D12). |
| Event / data format | **Yes** | [`schemas/effects-journal-entry.schema.json`](schemas/effects-journal-entry.schema.json) — one line of `effects.jsonl` |
| Type generation | No generated types | Hand-written signature contracts: [`api/effects_journal.pyi`](api/effects_journal.pyi), [`api/effects_park.pyi`](api/effects_park.pyi) |

## Data format

`schemas/effects-journal-entry.schema.json` (Draft 2020-12, `schema_version` 1) is the draft
this plan was written against. Implementation promotes it **byte-identically** to
`openspec/schemas/effects-journal-entry.schema.json` (design D11). A drift test compares the
two and locates this directory with `change_dir()`. There is no `install_assets` copy: the
module validates with the standard library and nothing reads the schema at runtime.

### Rules the module enforces beyond the schema

- `key` equals the key recomputed from the line's identity fields (`JournalCorrupt` otherwise).
- A serialized line is at most 4096 bytes including the newline; a journal holds at most
  2000 lines (`JournalFull`). Opening lines also need room for the lines that close every
  open effect (design D10).
- Event order per key follows the transition table in design D1.
- `attempt` on a `started` line is one more than the number of earlier `started` lines for the key.
- `attempt` on a `completed`, `failed` or `quarantined` line equals that number; the schema
  requires the field but cannot compare it.
- `history_digest` on a `parked` line is the one of the quarantine it acknowledges; a line that
  names another history is ignored (design D8, D9).

### Closed value sets

- `event`: `requested`, `started`, `completed`, `failed`, `cancelled`, `quarantined`, `parked`.
- `policy`: `replayable` < `verify_then_skip` < `never_replay`.
- Quarantine `reason_code`: `never_replay_interrupted`, `probe_unknown`, `probe_missing`,
  `replay_budget_exhausted`, `unknown_kind`, `merge_anomaly`, `journal_full`.
- Cancel `reason_code`: `aborted`, `superseded`, `operator_cancelled` (reserved for `ri-06`).
- `resolution` on `completed`: `executed`, `verified`, `operator`.

These sets, and the names in the `.pyi` files, are additive-only once this change lands.
Removing or renaming a value needs `schema_version` 2 (or key version `ek2_`).

## Python API contract

`api/effects_journal.pyi` lists every public name of `skills/shared/effects_journal.py` with
its parameters. Task 7.1 adds a conformance test that parses the stub and compares it with
the module (`__all__`, parameter names and kinds). Design.md section "Interfaces later
roadmap items build on" maps each downstream roadmap item to the names it may rely on.

`api/effects_park.pyi` is the one autopilot-side entry point.

## CLI contract

`python3 skills/shared/effects_journal.py status [--json] (--change-id ID | --journal PATH)`

- exit 0: no unresolved or quarantined effect
- exit 3: at least one unresolved (`started` / `indeterminate`) effect, none quarantined
- exit 4: at least one quarantined effect
- exit 2: usage error or corrupt journal (line number on stderr)
- `--json` prints `{"effects": N, "unresolved": [...], "quarantined": [...], "warnings": [...]}`,
  each item carrying `key`, `effect_kind`, `target`, `state`, `policy`, `attempts`, `reason_code`,
  `history_digest`.

`python3 skills/shared/effects_journal.py release --key KEY --verdict happened|not_performed --decided-by NAME --history-digest DIGEST [--result k=v ...] (--change-id ID | --journal PATH)`

- `DIGEST` is the effect's `history_digest` in the `status` output the verdict was decided on.
- exit 0: released; exit 1: key not quarantined, or its history changed since; exit 2: usage error or corrupt journal.

## Lock keys

Work packages lock `contract:` keys naming the files above, plus the file paths they write.
