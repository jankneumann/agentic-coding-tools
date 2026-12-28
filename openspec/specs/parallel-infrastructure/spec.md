# parallel-infrastructure Specification

## Purpose
TBD - created by archiving change judge-cross-vendor-finding-matching-in-consensus-synthesizer. Update Purpose after archive.
## Requirements
### Requirement: Judged Cross-Vendor Finding Matching

`ConsensusSynthesizer._match_all` MUST attempt a judged match, via
`system_one_decisions.decide()`, for candidate cross-vendor finding pairs
that share axis and file but are not resolved by the existing location or
snippet fast paths. Judged calls for all such pairs on one file MUST be
batched into a single `decide()` call carrying one `Noul` question per pair
over one shared per-file state. Pairs resolved by the location or snippet
fast paths MUST NOT trigger a `decide()` call.

When `system_one_decisions.decide()` is unavailable (not installed, or
returns `None`), matching for affected pairs MUST fall back to the existing
Jaccard token-similarity bands unchanged.

A match established only by the judged path MUST record `match_basis`
`"judged"`. A consensus finding whose match basis is `"judged"` MUST carry
`evidence_class` `"judgment"` regardless of its contributing findings' own
evidence classes, and MUST NOT be counted in `blocking_count`.

`MATCH_THRESHOLD` MUST be sourced from `review-rules.json`'s default layer
rather than a literal in the scoring path, for both `consensus_synthesizer.py`
and `review_ledger.py`.

#### Scenario: Fast-path pairs never call decide()

- **WHEN** two findings from different vendors match on the location+type or snippet fast path
- **THEN** `_match_all` resolves them without calling `system_one_decisions.decide()`

#### Scenario: Same-file, same-axis pairs are judged in one batched call

- **WHEN** a file has several candidate pairs unresolved by the fast paths, all sharing axis and file
- **THEN** exactly one `decide()` call is made for that file, carrying one Noul question per pair

#### Scenario: A judged match never raises blocking_count

- **WHEN** a judged-path match pairs two findings that are both deterministic evidence class
- **THEN** the resulting consensus finding's `evidence_class` is `"judgment"`
- **AND** it is not counted in `blocking_count`

#### Scenario: Decision helper unavailable falls back to Jaccard

- **WHEN** `system_one_decisions.decide()` returns `None` for a file's judgeable pairs
- **THEN** those pairs are scored by the existing Jaccard bands, unchanged

#### Scenario: MATCH_THRESHOLD has no literal in the scoring path

- **WHEN** `consensus_synthesizer.py` or `review_ledger.py` need the match threshold
- **THEN** the value is read from `review-rules.json`'s default layer, not a hardcoded float

### Requirement: OpenAI-Compatible Dispatcher Discovery

The review dispatcher SHALL construct an OpenAI-compatible adapter for configured `local` or
`openrouter` endpoints with a `base_url` after CLI and SDK discovery. A usable CLI SHALL retain
precedence over the endpoint adapter for the same agent.

#### Scenario: Endpoint-only agent is discoverable

- **WHEN** dispatch configuration contains a local/OpenRouter endpoint with no CLI or SDK block
- **THEN** review discovery SHALL return an OpenAI-compatible reviewer for that endpoint

#### Scenario: CLI retains precedence

- **WHEN** an agent has both a usable CLI and an OpenAI-compatible endpoint
- **THEN** review discovery SHALL select the CLI tier first

### Requirement: Dispatchable Vendor Verification

`review_dispatcher.py --check-vendors` SHALL count a vendor lane as available for a mode only after that mode is verified. For a CLI lane, verification SHALL use the tiered probe (`vendor_probe.py`, requirement *Tiered Local Vendor Probe*) with `reuse_fresh=False`, and SHALL write its results to the probe cache: a CLI lane/mode is verified only when L0 and L1 pass, L2 is not `auth_failed`, and the lane has no fresh runtime failure after the probe's clearing rules are applied — the same predicate `discover_reviewers` uses, so the INIT quorum count equals the lanes dispatch will use. For an SDK or API lane, verification SHALL remain the adapter's own authenticated no-op (such as a model-list call) run with a 10-second timeout. Credentials MAY be read only inside the adapter's existing credential path, and the probe SHALL NOT print, log, or return any environment value or credential. With `--json` it SHALL print `{"modes": {<mode>: {"verified": [...], "unverified": [{"vendor", "reason"}]}}, "probe_command": "<argv>"}` — `probe_command` naming the version argv — and keep its existing exit codes (0 at quorum, 2 below quorum or on probe failure); when the roster cannot be resolved it SHALL print `{"error": "<reason>", "modes": {}}` and exit 2. Unverified entries MAY carry the reasons `missing_flags`, `probe_failed`, `auth_failed`, `runtime_auth_required`, and `runtime_vendor_unavailable` in addition to `cli_not_found` and `probe_timeout`; verified entries MAY carry an additive `probe` object with tier details.

#### Scenario: A listed vendor without its CLI is unverified
- **WHEN** `agents.yaml` lists `codex` for mode `review` and no `codex` executable is on `PATH`
- **THEN** `--check-vendors --json` SHALL list `codex` under `unverified` with reason `cli_not_found`, and SHALL NOT count it toward `--min-vendors`

#### Scenario: A hanging dry invocation is unverified
- **WHEN** a lane's version command does not exit within 10 seconds
- **THEN** the lane SHALL be `unverified` with reason `probe_timeout`

#### Scenario: The probe never discloses credentials
- **WHEN** the test sets `ANTHROPIC_API_KEY=sk-test-SENTINEL-1234567890` and `OPENAI_API_KEY=sk-test-SENTINEL-0987654321` and runs `--check-vendors --json`
- **THEN** neither sentinel value SHALL appear in stdout, stderr, or the JSON, and no `env` or `printenv` subprocess SHALL have been spawned

#### Scenario: Check-vendors rejects a lane whose login has expired
- **WHEN** a lane's CLI is installed, its flags are all present, and its auth-status command exits 1
- **THEN** `--check-vendors --json` SHALL list it under `unverified` with reason `auth_failed` and SHALL NOT count it toward `--min-vendors`

#### Scenario: Check-vendors does not count a lane dispatch will skip
- **WHEN** a lane passes L0–L2 but has a fresh `vendor_unavailable` runtime failure
- **THEN** `--check-vendors --json` SHALL list it under `unverified` with reason `runtime_vendor_unavailable` and SHALL NOT count it toward `--min-vendors`

#### Scenario: Existing JSON keys and exit codes are preserved
- **WHEN** `--check-vendors --json --min-vendors 2` runs with one verified lane
- **THEN** the output SHALL contain `modes` and `probe_command` with their existing shapes and the process SHALL exit 2

### Requirement: Tiered Local Vendor Probe

The parallel-infrastructure skill SHALL provide one probe implementation,
`vendor_probe.py`, that evaluates each configured CLI lane on the local machine in three
token-free tiers: **L0 presence** (`shutil.which(command)`), **L1 capability** (the lane's
version command succeeds and every flag the lane's dispatch mode passes appears as a whole
token in that mode's help output), and **L2 auth**. L2 SHALL use exactly one method: when
`auth_status_args` is declared, `auth_ok` on exit 0 and `auth_failed` on non-zero exit
(`credential_files` ignored); otherwise, when `credential_files` is declared, `auth_ok` when every
listed path exists and `auth_failed` when any is missing; otherwise `auth_unknown`. A status
command that cannot be launched SHALL yield `auth_unknown`. Only the first line of version output,
truncated to 200 characters, SHALL be retained. Required flags SHALL be derived from the mode's
`dispatch_modes.<mode>.args` (tokens starting with `-`; `--flag=value` counted as `--flag`;
values and placeholder tokens such as `@review-findings-schema` skipped) and from the `cli`
`*_flag` keys of the same normalized projection the fingerprint uses (`model_flag` defaulting to
`-m`; `null` keys dropped), minus `probe.ignore_flags`; the help command for a mode SHALL be
`probe.help_args[<mode>]` when that mode is listed and `[command, <leading non-flag args>,
"--help"]` otherwise (a partial `help_args` map overrides only the modes it lists). Every declared probe argv
(`version_args`, `help_args` values, `auth_status_args`) SHALL be executed as arguments after
`cli.command` — `[command, *argv]` — never as a bare argv. Every probe subprocess SHALL run with `stdin` bound to
`DEVNULL` and a timeout of `min(10 s, remaining lane budget)`; a lane's subprocesses SHALL share a
25-second per-lane deadline (a subprocess with no budget left is not run and its tier is
`probe_timeout`); modes sharing a help argv SHALL run it once; and the probe SHALL NOT execute any dispatch-mode argument vector (so no model
request is ever sent). A non-zero exit or timeout of the version command SHALL fail L1 for every
mode of the lane with reason `probe_failed` or `probe_timeout`; a non-zero exit or timeout of a
help command SHALL fail L1 for the modes using it with the same reasons.

#### Scenario: A flag missing from help output fails L1 for that mode only
- **WHEN** a lane's `review` mode passes `--json-schema` and the fake CLI's `--help` output does not contain `--json-schema`, while its `alternative` mode's flags are all present
- **THEN** the probe SHALL report `review` as failed with reason `missing_flags` listing `--json-schema`, and SHALL report `alternative` as passed

#### Scenario: Subcommand flags are checked against subcommand help
- **WHEN** a lane declares `review: {args: ["exec", "-s", "read-only"]}` and no `probe.help_args`
- **THEN** the probe SHALL run `[command, "exec", "--help"]` and check it for `-s`

#### Scenario: Injected flags are required
- **WHEN** a lane declares `model_flag: "-m"` and the help output lacks `-m`
- **THEN** every mode of that lane SHALL fail L1 with `missing_flags` containing `-m`

#### Scenario: Value and placeholder tokens are not required flags
- **WHEN** a lane's `review` mode passes `["-p", "--output-format=json", "--json-schema", "@review-findings-schema"]`
- **THEN** the required flags for `review` SHALL be exactly `-p`, `--output-format`, `--json-schema`, plus the lane's injected `*_flag` values

#### Scenario: An undeclared model flag is still required
- **WHEN** a lane loaded from a raw `agents.yaml` omits `model_flag` and its help output lacks `-m`
- **THEN** every mode SHALL fail L1 with `missing_flags` containing `-m`, as it does when `model_flag: "-m"` is declared

#### Scenario: Ignored flags are not required
- **WHEN** a lane's `review` mode passes `--json-schema`, help output lacks it, and the lane declares `probe: {ignore_flags: ["--json-schema"]}`
- **THEN** `review` SHALL pass L1

#### Scenario: A partial help override leaves other modes on generated help
- **WHEN** a lane declares `probe: {help_args: {review: ["exec", "--help"]}}` and its `alternative` mode passes `["-p"]`
- **THEN** the probe SHALL check `review` against `[command, "exec", "--help"]` and `alternative` against `[command, "--help"]`

#### Scenario: Version output is truncated before it is stored
- **WHEN** a fake version command prints a 500-character first line followed by more lines
- **THEN** the stored `cli_version` SHALL be the first 200 characters of the first line only

#### Scenario: A lane without a probe block keeps today's behaviour
- **WHEN** a lane's `cli` block has no `probe` key
- **THEN** L1 SHALL be decided by `<command> --version` alone, and L2 SHALL be `auth_unknown`

#### Scenario: A failing version command fails every mode
- **WHEN** the lane's version command exits 1
- **THEN** every mode SHALL fail L1 with reason `probe_failed`, and no help command SHALL be run

#### Scenario: Modes sharing a help command run it once
- **WHEN** a lane's `review` and `alternative` modes both resolve to the help argv `[command, "--help"]`
- **THEN** the fake CLI SHALL record exactly one `--help` invocation, and both modes SHALL be evaluated against its output

#### Scenario: The per-lane deadline bounds a slow lane
- **WHEN** every subprocess of a lane's fake CLI sleeps for 9 seconds and the lane has a version command, two distinct help commands, and an auth-status command
- **THEN** the lane's probe SHALL finish within 26 seconds, and every tier whose subprocess was cut short or not started SHALL be recorded `probe_timeout`

#### Scenario: A status command takes precedence over credential files
- **WHEN** a lane declares both `auth_status_args` (fake command exits 1) and `credential_files` (all exist)
- **THEN** L2 SHALL be `auth_failed` with method `status_command`

#### Scenario: A missing credential file fails auth
- **WHEN** a lane declares only `credential_files: ["~/.fake/auth.json"]` and the file does not exist
- **THEN** L2 SHALL be `auth_failed` with method `credential_files`

#### Scenario: A hanging auth command times out without failing auth
- **WHEN** the lane's auth-status command does not exit within 10 seconds
- **THEN** L2 SHALL be `probe_timeout`, the subprocess SHALL be killed, and the lane SHALL NOT be excluded from discovery on that basis

#### Scenario: An auth command that cannot be launched is unknown
- **WHEN** a lane declares `auth_status_args` and launching the command raises `FileNotFoundError`
- **THEN** L2 SHALL be `auth_unknown` and the lane SHALL NOT be excluded on that basis

#### Scenario: Auth output is never captured
- **WHEN** a fake auth-status command prints `sk-test-SENTINEL-AUTH-42` and exits 0
- **THEN** L2 SHALL be `auth_ok`, and the sentinel SHALL NOT appear in the probe's return value, stdout, stderr, logs, or cache file

#### Scenario: Credential files are checked for existence only
- **WHEN** a lane declares `credential_files: ["~/.fake/auth.json"]` and that file exists with unreadable permissions (mode `0000`)
- **THEN** L2 SHALL be `auth_ok` without the file being opened

### Requirement: Per-Machine Probe Cache

Probe results SHALL be persisted to a per-user cache outside any repository, at
`$AGENTIC_PROBE_CACHE`, else `$XDG_CACHE_HOME/agentic-coding-tools/vendor-probe.json`, else
`~/.cache/agentic-coding-tools/vendor-probe.json` (first match wins), conforming to
`contracts/vendor-probe-cache.schema.json`. Each entry SHALL record the lane's resolved CLI
path, CLI version, a sha256 fingerprint, and the probe time. The fingerprint SHALL be computed
over a normalized projection of the `cli` block — `command`, each mode's `args`, every `*_flag`
key (with `model_flag` defaulting to `-m`, and any other `*_flag` key whose value is `null`
treated as absent), and `probe` (absent treated as `null`, distinct from a declared `{}`) — so that the
same lane fingerprints identically whether it was loaded from a local `agents.yaml`,
`AGENTS_YAML`, or `/agents/dispatch-configs`. An entry SHALL be fresh only while its TTL
(default 24 hours) has not elapsed and its CLI path and fingerprint match the current
environment. Runtime failures SHALL be stored in a separate `runtime_failures` map keyed by lane,
recordable without a probe entry and unaffected by fingerprint changes. Every write SHALL be a
read-modify-write under an in-process lock and, where `fcntl` is available, an exclusive file
lock, followed by an atomic replace; the file SHALL be created with mode `0600`. A cache that
cannot be parsed SHALL be treated as empty. A failure to write the cache (any `OSError`) SHALL be
logged at WARNING and SHALL NOT fail the caller: `probe_lanes()` SHALL still return the results it
computed, so `vendor_health`, the watchdog, `--check-vendors`, and `report` work on a read-only or
absent cache directory.

#### Scenario: Cache path precedence
- **WHEN** `AGENTIC_PROBE_CACHE` and `XDG_CACHE_HOME` are both set
- **THEN** the cache SHALL be read from and written to `$AGENTIC_PROBE_CACHE`; with only `XDG_CACHE_HOME` set it SHALL be `$XDG_CACHE_HOME/agentic-coding-tools/vendor-probe.json`; with neither, `~/.cache/agentic-coding-tools/vendor-probe.json`

#### Scenario: The cache file is private
- **WHEN** the probe writes the cache file for the first time
- **THEN** the file SHALL have mode `0600`

#### Scenario: Declaring an empty probe block invalidates a version-only entry
- **WHEN** a fresh entry exists for a lane with no `probe` key and the lane is edited to declare `probe: {}`
- **THEN** the fingerprint SHALL differ and the entry SHALL be treated as stale

#### Scenario: Changing the CLI invalidates its entry
- **WHEN** a fresh entry exists for `codex-local` and the `codex` on `PATH` now resolves to a different realpath
- **THEN** the entry SHALL be treated as stale

#### Scenario: Changing the lane config invalidates its entry
- **WHEN** a fresh entry exists and the lane's `dispatch_modes` args are edited
- **THEN** the fingerprint SHALL differ and the entry SHALL be treated as stale

#### Scenario: The same lane fingerprints identically across config sources
- **WHEN** `codex-local` is loaded once from a local `agents.yaml` that omits `model_flag` and once from a `/agents/dispatch-configs` payload that serializes `model_flag: "-m"` and `prompt_via_stdin: false`
- **THEN** both SHALL produce the same `config_fingerprint`

#### Scenario: A defaulted version argv fingerprints like an absent one
- **WHEN** one source carries `probe: {auth_status_args: ["auth", "status"]}` and another carries the same block plus `version_args: ["--version"]`
- **THEN** both SHALL produce the same `config_fingerprint`

#### Scenario: Editing a model list does not invalidate capability results
- **WHEN** a fresh entry exists and only the lane's `model_fallbacks` are edited
- **THEN** the fingerprint SHALL be unchanged and the entry SHALL remain fresh

#### Scenario: Concurrent writers do not lose updates
- **WHEN** two threads record runtime failures for `grok-local` and `pi-local` at the same time against the same cache file
- **THEN** after both complete the cache SHALL contain both runtime failures and SHALL validate against the schema

#### Scenario: An expired entry is stale
- **WHEN** an entry's `probed_at` is older than its `ttl_seconds`
- **THEN** the entry SHALL be treated as stale and SHALL NOT exclude the lane

#### Scenario: An unwritable cache does not fail a probe
- **WHEN** `probe_lanes()` runs and the cache directory is read-only
- **THEN** it SHALL log a warning and return the computed results

#### Scenario: A corrupt cache does not break dispatch
- **WHEN** the cache file contains `{not json`
- **THEN** reads SHALL return no entries, dispatch SHALL proceed unfiltered, and the next probe SHALL overwrite the file with a valid document

### Requirement: Cache-Filtered Reviewer Discovery

`discover_reviewers` SHALL exclude a lane for a mode when a fresh cache entry records, for that
lane, `cli_not_found`, `auth_failed`, a fresh runtime failure, or `missing_flags` or
`probe_failed` for that mode. `probe_timeout` SHALL NOT exclude a lane. Missing or stale entries
SHALL NOT exclude a lane, and discovery SHALL NOT start probe
subprocesses. Each exclusion SHALL be logged with lane, mode, and reason, and SHALL be recorded in
the review dispatch manifest as an `excluded_lanes` entry `{vendor, mode, reason, since}` (where
`since` is the entry's `probed_at` or the runtime failure's `observed_at`), so a narrowed round is
visible in the artefact operators read.
`AGENTIC_PROBE_IGNORE_CACHE=1` SHALL disable the filter. When dispatch classifies a lane failure
as `auth_required` or `vendor_unavailable` from the stderr of a non-zero-exit invocation, the
dispatcher SHALL record a runtime failure for
that lane in the cache with a 1-hour TTL, whether or not a probe entry exists for it; a failure to
write SHALL be logged and SHALL NOT alter the dispatch result. A later probe with L2 `auth_ok`
with method `status_command`, whose auth subprocess started after the failure's `observed_at`,
SHALL clear an `auth_required` failure (an `auth_ok` from
`credential_files` SHALL NOT); a `vendor_unavailable` (billing/credits) failure SHALL clear only
when its TTL expires.

#### Scenario: A remembered auth failure skips the lane in the next run
- **WHEN** run 1 dispatches `grok-local`, which fails with error class `auth_required`, and run 2 starts within one hour
- **THEN** run 2's `discover_reviewers` SHALL omit `grok-local` and log reason `runtime_auth_required`

#### Scenario: A probe that started before the failure does not clear it
- **WHEN** a re-probe's auth-status command for `codex-local` starts at T, a dispatch records `auth_required` at T+1 s, and the auth command exits 0 at T+2 s
- **THEN** the runtime failure SHALL remain

#### Scenario: A remembered auth failure expires
- **WHEN** a lane's `auth_required` runtime failure is older than its 1-hour TTL
- **THEN** `discover_reviewers` SHALL include the lane

#### Scenario: A passing status command clears a remembered auth failure
- **WHEN** `codex-local` (L2 via `auth_status_args`) has a fresh `auth_required` runtime failure and a re-probe's auth-status command exits 0
- **THEN** the runtime failure SHALL be removed and `discover_reviewers` SHALL include `codex-local`

#### Scenario: Cache-driven exclusions appear in the dispatch manifest
- **WHEN** `discover_reviewers` omits `grok-local` for reason `runtime_auth_required`
- **THEN** the round's review manifest SHALL contain an `excluded_lanes` entry naming `grok-local`, the mode, the reason, and the failure's `observed_at`

#### Scenario: A known-broken CLI is not dispatched
- **WHEN** a fresh entry records L1 `probe_failed` for `codex-local`'s `review` mode
- **THEN** `discover_reviewers` SHALL omit `codex-local` for `review` and log reason `probe_failed`

#### Scenario: Credential-file evidence does not clear a runtime auth failure
- **WHEN** `grok-local` (L2 via `credential_files`) has a fresh `auth_required` runtime failure and a re-probe reports L2 `auth_ok` because the file exists
- **THEN** the runtime failure SHALL remain until its TTL expires

#### Scenario: A billing failure is not cleared by a passing auth probe
- **WHEN** `pi-local` has a fresh `vendor_unavailable` runtime failure and a re-probe reports L2 `auth_ok`
- **THEN** the runtime failure SHALL remain and `discover_reviewers` SHALL still omit `pi-local` with reason `runtime_vendor_unavailable` until the TTL expires

#### Scenario: A zero-exit review that mentions 402 is not remembered as unavailable
- **WHEN** `codex-local` exits 0 with unparseable stdout containing `HTTP 402 Payment Required` as review prose, and the per-run result is classified `vendor_unavailable`
- **THEN** no runtime failure SHALL be recorded for `codex-local`, and the next run's `discover_reviewers` SHALL include it

#### Scenario: An unwritable cache does not fail the review
- **WHEN** a lane fails with `auth_required` and the cache directory is read-only
- **THEN** the dispatcher SHALL log a warning and return the same `ReviewResult` it returns without this change

#### Scenario: Missing cache never narrows the roster
- **WHEN** no cache file exists
- **THEN** `discover_reviewers` SHALL return the same reviewers it returns without this change

#### Scenario: Ignore switch restores the full roster
- **WHEN** a fresh entry marks `codex-local` `auth_failed` and `AGENTIC_PROBE_IGNORE_CACHE=1` is set
- **THEN** `codex-local` SHALL be eligible for discovery

### Requirement: Empty Verification Cannot Pass

`PackageExecutor.build_result` SHALL set `verification.passed` to `true` only when
`verification_steps` is non-empty and every step has `passed: true`; an empty step
list SHALL produce `verification.passed == false`.
`validate_work_result.validate_verification_consistency` SHALL report an error for a
result whose `verification.steps` is empty, whatever its `verification.passed` value.
It SHALL also report an error naming the step for any step with `passed: true` that
has `method: not_run`, or an integer `exit_code` other than 0, or evidence with
neither `artifacts` nor `metrics` entries. A step with `passed: false` SHALL NOT be
reported by these step rules.

<!-- Scenario ID: parallel-infrastructure.empty-steps-not-passed -->
#### Scenario: build_result with zero steps does not pass

- **WHEN** `build_result` is called with `status="completed"` and `verification_steps=[]`
- **THEN** the returned result has `verification.passed == false`
- **AND** its `outcome` is not `PASS`

<!-- Scenario ID: parallel-infrastructure.empty-steps-validation-error -->
#### Scenario: validate_work_result reports zero steps as an error

- **WHEN** `validate_result` is given a result with `verification.steps == []`
- **THEN** `checks.verification_consistency.passed` is `false` and its errors name the empty step list
- **AND** `valid` is `false`
- **AND** the same holds when the result claims `verification.passed == true`

<!-- Scenario ID: parallel-infrastructure.not-run-step-cannot-pass -->
#### Scenario: A not_run step claiming a pass is rejected

- **WHEN** a result contains a step with `method: not_run` and `passed: true`
- **THEN** `checks.verification_consistency` reports an error naming that step

<!-- Scenario ID: parallel-infrastructure.nonzero-exit-cannot-pass -->
#### Scenario: A step with a non-zero exit code claiming a pass is rejected

- **WHEN** a result contains a step with `exit_code: 1` and `passed: true`
- **THEN** `checks.verification_consistency` reports an error naming that step and its exit code
- **AND** `valid` is `false`
- **AND** the same step with `passed: false` is not reported

<!-- Scenario ID: parallel-infrastructure.empty-evidence-cannot-pass -->
#### Scenario: A passing step with no evidence is rejected

- **WHEN** a result contains a step with `passed: true` and `evidence: {"artifacts": [], "metrics": {}}`, whatever its `kind`
- **THEN** `checks.verification_consistency` reports an error naming that step's missing evidence
- **AND** a single artifact or a single metric is enough evidence to clear the error

### Requirement: Reported Head Commit Is the Package's Own Commit

`validate_work_result.validate_result` SHALL accept an optional `worktree_path`. When
it is supplied, a `commit_resolves` check SHALL run `git` with `worktree_path` as the
working directory and with inherited repository-location variables such as `GIT_DIR`
removed from its environment. It SHALL pass only when all of these hold:
`git rev-parse --verify --quiet <git.head.commit>^{commit}` exits 0; the commit is
reachable from the package branch (`git merge-base --is-ancestor`), where the package
branch is `refs/heads/<git.head.branch>` when the result reports a branch and the
worktree's `HEAD` otherwise; and the commit is not the commit that `git.base.ref`
resolves to. It SHALL fail with an error naming the commit and the worktree when any
of these does not hold, when the base ref or the package branch does not resolve, or
when `worktree_path` is not a git working tree.
When `worktree_path` is not supplied, the `commit_resolves` check SHALL be recorded
with `skipped: true` and SHALL NOT change `valid`. The CLI SHALL accept
`--worktree PATH` and pass it as `worktree_path`.

<!-- Scenario ID: parallel-infrastructure.absent-commit-fails -->
#### Scenario: A commit absent from the worktree fails validation

- **WHEN** `validate_result` is given a result whose `git.head.commit` does not exist in the repository at `worktree_path`
- **THEN** `checks.commit_resolves.passed` is `false` and its error names the commit
- **AND** `valid` is `false`
- **AND** the same holds when `worktree_path` is a directory that is not a git working tree, and the error names the path

<!-- Scenario ID: parallel-infrastructure.present-commit-passes -->
#### Scenario: A commit present in the worktree passes the check

- **WHEN** `git.head.commit` is the HEAD commit of the package branch checked out at `worktree_path`, one commit ahead of `git.base.ref`
- **THEN** `checks.commit_resolves.passed` is `true`

<!-- Scenario ID: parallel-infrastructure.unreachable-commit-fails -->
#### Scenario: A commit not reachable from the package branch fails validation

- **WHEN** `git.head.commit` exists in the repository at `worktree_path` but only on another branch, or only as a dangling commit
- **THEN** `checks.commit_resolves.passed` is `false` and its error says the commit is not reachable from the package branch
- **AND** `valid` is `false`
- **AND** the same holds when the result reports no `git.head.branch` and the commit is not reachable from the worktree's `HEAD`

<!-- Scenario ID: parallel-infrastructure.head-equals-base-fails -->
#### Scenario: A head commit equal to the base commit fails validation

- **WHEN** `git.head.commit` is the commit that `git.base.ref` resolves to, so the package made no commit
- **THEN** `checks.commit_resolves.passed` is `false` and its error says the package made no commit
- **AND** `valid` is `false`
- **AND** a `git.base.ref` or `git.head.branch` that does not resolve also fails the check

<!-- Scenario ID: parallel-infrastructure.commit-check-skipped-recorded -->
#### Scenario: No worktree path records a skipped check

- **WHEN** `validate_result` is called without `worktree_path`
- **THEN** `checks.commit_resolves` has `skipped: true`
- **AND** the check does not by itself make `valid` false

<!-- Scenario ID: parallel-infrastructure.cli-worktree-flag -->
#### Scenario: The CLI exits non-zero for an absent commit

- **WHEN** `validate_work_result.py <result.json> --worktree <path>` runs on a result naming an absent commit
- **THEN** the process exits 1 and the output names the `commit_resolves` failure

### Requirement: Explicit Result Outcome and Step Method

The work-queue result schema SHALL define an optional top-level `outcome` with values
`PASS`, `ISSUES` and `BLOCKED`, and an optional per-step `method` with values
`executed`, `ci`, `inspected` and `not_run`. A result's effective outcome SHALL be its
`outcome` when present, and otherwise SHALL be derived as: `BLOCKED` when `status` is
`failed`; `PASS` when `status` is `completed`, `verification.steps` is non-empty,
`verification.passed` is `true`, every step has `passed: true` and `scope_check.passed`
is not `false`; `ISSUES`
otherwise. `build_result` SHALL always emit `outcome`: when no `outcome` argument is
supplied it SHALL be the derived value, and a supplied value SHALL be emitted
unchanged so that validation judges it. `build_failure_result` SHALL emit its synthetic step with `method: not_run`.
Validation SHALL report an error when `outcome` is `PASS` but the derivation from the
evidence is not `PASS`, and when `status` is `failed` and `outcome` is present and not
`BLOCKED`. An `outcome` of `ISSUES` or `BLOCKED` over passing evidence SHALL be valid.

<!-- Scenario ID: parallel-infrastructure.build-result-emits-outcome -->
#### Scenario: build_result emits the derived outcome

- **WHEN** `build_result` is called with `status="completed"`, in-scope files and one passing step
- **THEN** the result has `outcome == "PASS"`
- **AND** when called with `status="failed"` the result has `outcome == "BLOCKED"`
- **AND** when called with a failing step the result has `outcome == "ISSUES"`

<!-- Scenario ID: parallel-infrastructure.pass-contradicted-rejected -->
#### Scenario: A PASS outcome contradicted by evidence is rejected

- **WHEN** a result has `outcome: PASS` and a failing step, or a failed scope check, or `status: failed`
- **THEN** validation reports an outcome-consistency error and `valid` is `false`
- **AND** the same holds for a result with `status: failed` and `outcome: ISSUES`

<!-- Scenario ID: parallel-infrastructure.downgrade-allowed -->
#### Scenario: A worker may downgrade its own outcome

- **WHEN** a result has `outcome: ISSUES` and all evidence passes
- **THEN** validation reports no outcome-consistency error
- **AND** the effective outcome is `ISSUES`

### Requirement: Package Acceptance Only From a Validated PASS

`result_validator.accept_package_result(result_data, package_def,
expected_contracts_revision, expected_plan_revision, worktree_path)` SHALL return a
frozen `PackageAcceptance` carrying `package_id`, `accepted`, the effective `outcome`
and a sequence of `reasons`. It SHALL be accepted only when full Phase C1 validation is
valid, the `commit_resolves` check ran (was not skipped) and passed, every
`files_modified` entry falls within the package definition's own `scope.write_allow`
and outside its `scope.deny`, and is a normalized repo-relative POSIX path (no leading
`/`, no backslash, no empty, `.` or `..` segment), since glob matching is string matching
(the result's echoed `scope` is not authoritative, and a
package definition without `scope.write_allow` is refused rather than skipped), the
effective outcome is `PASS`, and the result's `package_id`, when present, equals the
package definition's; otherwise `reasons` SHALL name every failed condition. A
malformed result (including a step missing a required field) SHALL be refused with a
reason, never raise.
`DAGScheduler.mark_completed(package_id, acceptance)` SHALL mark the package
`completed` only when `acceptance` is a `PackageAcceptance` for the same package with
`accepted == true`, and SHALL return `true` in that case. Otherwise it SHALL mark the
package `failed` with an error listing the reasons, and SHALL return `false`, so
packages depending on it do not become ready.

<!-- Scenario ID: parallel-infrastructure.accept-pass -->
#### Scenario: A validated PASS result is accepted and completes the package

- **WHEN** a schema-valid result with one passing step and a commit that resolves in the given worktree is passed to `accept_package_result`
- **THEN** the acceptance is accepted with outcome `PASS`
- **AND** `mark_completed` with it returns `true` and the package's dependants become ready

<!-- Scenario ID: parallel-infrastructure.failed-result-not-completed -->
#### Scenario: A failed or BLOCKED result does not complete the package

- **WHEN** the package's result has `status: failed` or `outcome: BLOCKED`, and its acceptance is passed to `mark_completed`
- **THEN** `mark_completed` returns `false`
- **AND** the package state is `failed`, not `completed`
- **AND** its dependants are not returned by `get_ready_packages`

<!-- Scenario ID: parallel-infrastructure.skipped-commit-check-refused -->
#### Scenario: Acceptance refuses an unchecked commit

- **WHEN** `accept_package_result` is called with `worktree_path=None`
- **THEN** the acceptance is not accepted and its reasons name the unchecked commit

<!-- Scenario ID: parallel-infrastructure.package-scope-authoritative -->
#### Scenario: A worker that broadens its echoed scope is refused

- **WHEN** a result echoes `scope.write_allow: ["**"]` and modifies a file outside the package definition's `scope.write_allow`
- **THEN** `accept_package_result` returns a non-accepted verdict whose reasons name the `package_scope` check

<!-- Scenario ID: parallel-infrastructure.path-traversal-refused -->
#### Scenario: A traversal path that string-matches the package scope is refused

- **WHEN** a result's `files_modified` contains `src/api/../../SECRET.md` and the package definition's `scope.write_allow` is `src/api/**`
- **THEN** `accept_package_result` returns a non-accepted verdict whose reasons name the `package_scope` check

<!-- Scenario ID: parallel-infrastructure.malformed-step-refused -->
#### Scenario: A malformed step is refused, not raised

- **WHEN** a result claims `verification.passed: true` and has a failing step with no `name`
- **THEN** `accept_package_result` returns a non-accepted verdict instead of raising

<!-- Scenario ID: parallel-infrastructure.mismatched-acceptance-refused -->
#### Scenario: An acceptance for a different package is refused

- **WHEN** `mark_completed("wp-a", acceptance)` is called with an accepted acceptance for `wp-b`, or with a value that is not a `PackageAcceptance`
- **THEN** it returns `false` and `wp-a` is not completed

### Requirement: Integration Gate Blocks Non-Passing Results

`IntegrationOrchestrator.record_package_result(package_id, result, acceptance=None)`
SHALL store the acceptance verdict with the result. `check_integration_gate` SHALL
return status `blocked_incomplete` when any implementation package has no result, and
otherwise SHALL return status `blocked_not_passing` when any implementation package's
result has no acceptance verdict, a verdict that is not accepted, or an accepted
verdict without an override whose `result_digest` is not `digest_result` of the
recorded result, naming those packages and their reasons under `not_passing`, before
any review-findings check runs. `accept_package_result` SHALL set `result_digest` to
`digest_result` of the result it judged.
The execution summary SHALL report each package's effective outcome and acceptance.

<!-- Scenario ID: parallel-infrastructure.gate-blocks-failed-result -->
#### Scenario: The gate blocks a package whose only result is failed or BLOCKED

- **WHEN** every implementation package has a recorded result and review, and one package's only result is `status: failed` or `outcome: BLOCKED` with its non-accepted acceptance
- **THEN** `check_integration_gate` returns status `blocked_not_passing`
- **AND** `not_passing` names that package

<!-- Scenario ID: parallel-infrastructure.gate-blocks-missing-acceptance -->
#### Scenario: A result recorded without an acceptance verdict blocks the gate

- **WHEN** a result is recorded with `acceptance=None`
- **THEN** `check_integration_gate` returns `blocked_not_passing` with a reason naming the missing verdict

<!-- Scenario ID: parallel-infrastructure.gate-blocks-acceptance-for-another-result -->
#### Scenario: An acceptance issued for a different result blocks the gate

- **WHEN** a failed result is recorded with an accepted verdict that was made for a different, passing result of the same package
- **THEN** `check_integration_gate` returns `blocked_not_passing` with the reason "acceptance was not issued for the recorded result"
- **AND** the same holds for an accepted verdict that carries no `result_digest`

<!-- Scenario ID: parallel-infrastructure.summary-reports-acceptance -->
#### Scenario: The execution summary reports outcome and acceptance

- **WHEN** `generate_execution_summary` runs after one accepted and one refused result are recorded
- **THEN** each package's entry carries its effective outcome and whether it was accepted

<!-- Scenario ID: parallel-infrastructure.gate-passes-accepted -->
#### Scenario: Accepted results with clean reviews pass the gate

- **WHEN** every implementation package has an accepted result and a review with no blocking findings
- **THEN** `check_integration_gate` returns status `pass`

### Requirement: Recorded Acceptance Override

`PackageAcceptance.override_for(package_id, reason, approver)` SHALL return an accepted
acceptance whose `override` records the reason and approver, and SHALL raise
`ValueError` when either is blank. Constructing a `PackageAcceptance` with
`accepted == true` SHALL raise `ValueError` unless its `outcome` is `PASS` or it
carries an override with a non-blank reason and approver. The integration gate
response SHALL list every
overridden package under `overrides`, and `DAGScheduler.get_status_summary` SHALL
report the override on each package completed through one.

<!-- Scenario ID: parallel-infrastructure.override-recorded -->
#### Scenario: An override completes the package and is visible

- **WHEN** `mark_completed` is called with `PackageAcceptance.override_for("wp-a", "flaky CI, rerun green", "operator")`
- **THEN** it returns `true`
- **AND** the status summary for `wp-a` carries the reason and approver
- **AND** a gate that passes with that acceptance lists `wp-a` under `overrides`

<!-- Scenario ID: parallel-infrastructure.override-blank-rejected -->
#### Scenario: A blank override reason or approver is rejected

- **WHEN** `PackageAcceptance.override` is called with a blank reason or approver
- **THEN** it raises `ValueError`

<!-- Scenario ID: parallel-infrastructure.silent-accept-impossible -->
#### Scenario: An accepted verdict cannot be built without PASS or an override

- **WHEN** `PackageAcceptance("wp-a", True, None)` or `PackageAcceptance("wp-a", True, "ISSUES")` is constructed directly
- **THEN** it raises `ValueError`
- **AND** so does a directly passed override with a blank reason or a missing approver

### Requirement: Existing Work-Queue Result Emitters Remain Valid

The `outcome` and `method` schema fields SHALL be optional, `schema_version` SHALL
remain `1`, and the schema under `openspec/schemas/` and its installed copy under
`skills/parallel-infrastructure/install_assets/openspec/schemas/` SHALL be
byte-identical. Results produced by `build_result` and `build_failure_result`, and a
result that carries neither new field, SHALL validate against the schema.

<!-- Scenario ID: parallel-infrastructure.emitters-validate -->
#### Scenario: Every emitter's output validates against the schema

- **WHEN** the outputs of `build_result` (passing and failing) and `build_failure_result` are validated against `work-queue-result.schema.json`
- **THEN** each has no schema errors

<!-- Scenario ID: parallel-infrastructure.legacy-result-validates -->
#### Scenario: A legacy result without the new fields still validates

- **WHEN** a result with one passing step and no `outcome` or `method` fields is validated
- **THEN** it has no schema errors and its effective outcome is `PASS`

<!-- Scenario ID: parallel-infrastructure.schema-copies-identical -->
#### Scenario: Both schema copies are identical

- **WHEN** the two copies of `work-queue-result.schema.json` are compared
- **THEN** their bytes are equal

