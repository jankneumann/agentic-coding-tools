## ADDED Requirements

### Requirement: Subscription Headless Dispatch Gate

`discover_reviewers` SHALL NOT select a CLI lane whose `cli.auth` is `subscription` unless the
lane's `policy_vendor` appears in `policies.subscription_headless.allow` and, when that entry
declares `modes`, the requested dispatch mode is one of them. A CLI lane whose
dispatch configuration carries no `auth` value SHALL be treated as `subscription`, and an absent
`policies.subscription_headless` block SHALL be treated as an empty allow list. The gate SHALL be
evaluated before tier selection and on every discovery; its outcome SHALL NOT be read from or
written to the probe cache, and `AGENTIC_PROBE_IGNORE_CACHE=1` SHALL NOT disable it. Each excluded
lane SHALL be logged and recorded in `last_exclusions` and in the review manifest's
`excluded_lanes` as `{vendor, mode, reason: "policy_subscription_headless_denied", since: null}`.
After a policy exclusion the vendor's remaining lanes (SDK, `api_key` CLI, OpenAI-compatible)
SHALL be considered in the existing tier order, and when none can dispatch the vendor SHALL be
skipped. No environment variable or command-line option SHALL re-enable an excluded lane.
`--check-vendors` SHALL report an excluded lane under `unverified` with the same reason and SHALL
NOT count it toward `--min-vendors`. The gate SHALL apply only to vendor CLI processes the
dispatcher starts; it SHALL NOT inspect, block, or alter coordinator work-queue claims made by a
session a human started.

#### Scenario: A denied subscription lane falls through to the vendor's SDK lane
- **WHEN** `claude-local` declares `auth: subscription`, `claude` is not in the allow list, the `claude` binary is on `PATH`, and `claude-remote` has an SDK block whose API key resolves
- **THEN** `discover_reviewers` SHALL return the `claude_code` reviewer with `dispatch_tier` `sdk`
- **AND** `last_exclusions` SHALL contain `claude-local` with reason `policy_subscription_headless_denied`

#### Scenario: A denied vendor with no metered lane is skipped
- **WHEN** `antigravity-local` declares `auth: subscription`, `antigravity` is not in the allow list, and no SDK or OpenAI-compatible lane exists for that vendor
- **THEN** `discover_reviewers` SHALL return no reviewer for `antigravity`
- **AND** no `agy` subprocess SHALL be started

#### Scenario: An allowed subscription lane is selected as before
- **WHEN** `grok-local` declares `auth: subscription` and `grok` is in the allow list
- **THEN** `discover_reviewers` SHALL return `grok-local` with `dispatch_tier` `cli`

#### Scenario: An allowed vendor is denied for a mode outside its entry
- **WHEN** the allow entry for `antigravity` declares `modes: [review, quick]` and discovery runs for mode `alternative`
- **THEN** `antigravity-local` SHALL be excluded with reason `policy_subscription_headless_denied` and mode `alternative`
- **AND** discovery for mode `review` SHALL return `antigravity-local` with `dispatch_tier` `cli`

#### Scenario: A lane with no auth value is denied
- **WHEN** a dispatch configuration from an older coordinator carries a `cli` block with no `auth` key and the lane's vendor is not in the allow list
- **THEN** the lane SHALL be excluded with reason `policy_subscription_headless_denied`

#### Scenario: The gate cannot be bypassed from the environment
- **WHEN** `AGENTIC_PROBE_IGNORE_CACHE=1` is set and a subscription lane's vendor is not in the allow list
- **THEN** the lane SHALL still be excluded

#### Scenario: Check-vendors does not count a policy-excluded lane
- **WHEN** `--check-vendors --json --min-vendors 2` runs with one allowed lane verified and one lane excluded by policy
- **THEN** the excluded lane SHALL appear under `unverified` with reason `policy_subscription_headless_denied` and the process SHALL exit 2

#### Scenario: A manually started subscription session is unaffected
- **WHEN** a human has started a `claude` session that claims work-queue tasks, and `claude` is not in the allow list
- **THEN** the session's claims SHALL succeed exactly as without this policy
- **AND** `discover_reviewers` SHALL still exclude `claude-local` from dispatcher-started review

### Requirement: Subscription Lane Concurrency Cap

Before starting a CLI process for a lane whose `cli.auth` is `subscription`, the dispatcher SHALL
acquire one of the vendor's `max_parallel` slots from the allow entry (default 1), and SHALL hold
it until the process exits or is killed on timeout. Slots SHALL be shared by every dispatcher
process on the machine and SHALL be released when the holding process terminates for any reason.
A dispatch that cannot acquire a slot SHALL wait within its own timeout budget and, when the
budget is exhausted, SHALL fail with reason `subscription_parallel_limit` without starting the
vendor CLI. That failure SHALL NOT be recorded as a runtime failure in the probe cache and SHALL
NOT count toward circuit-breaker thresholds. Lanes declaring `api_key` or `none` SHALL NOT be
capped by this requirement.

#### Scenario: A second concurrent dispatch waits for the first
- **WHEN** `max_parallel` for `codex` is 1 and two dispatcher processes dispatch `codex-local` at the same time
- **THEN** at most one `codex` subprocess SHALL be running at any moment
- **AND** the second SHALL start after the first exits

#### Scenario: A dispatch that cannot get a slot in time fails without running
- **WHEN** a slot for `grok` is held for longer than a second dispatch's timeout budget
- **THEN** the second dispatch SHALL fail with reason `subscription_parallel_limit` and no `grok` subprocess SHALL have been started for it
- **AND** no runtime failure for `grok-local` SHALL be written to the probe cache

#### Scenario: A crashed holder releases its slot
- **WHEN** a dispatcher process holding the only `claude` slot is killed
- **THEN** a later dispatch SHALL acquire the slot without manual cleanup

#### Scenario: A raised cap admits that many processes
- **WHEN** `max_parallel` for `codex` is 2 and three dispatches start together
- **THEN** two `codex` subprocesses SHALL run concurrently and the third SHALL wait

#### Scenario: API-key lanes are not capped
- **WHEN** two dispatches to `pi-local` (`auth: api_key`) start together
- **THEN** both SHALL start without waiting for a slot

### Requirement: Credential Isolation by Lane Auth

`vendor_subprocess_env` SHALL build a CLI lane's environment according to its `cli.auth`. For a
`subscription` lane it SHALL omit `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`,
`GEMINI_API_KEY`, `GOOGLE_API_KEY`, and `XAI_API_KEY` even when the vendor prefix allowlist or
`REVIEW_DISPATCH_ENV_PASSTHROUGH` would otherwise pass them. For an `api_key` lane it SHALL pass
the lane's declared `api_key_env` and SHALL omit every other name in that list. `can_dispatch`
SHALL return false for an `api_key` lane whose declared variable is unset or empty. A `none` lane's
environment SHALL be unchanged by this requirement.

#### Scenario: A subscription lane never receives an API key
- **WHEN** `OPENAI_API_KEY` is set and `codex-local` declares `auth: subscription`
- **THEN** the environment built for `codex-local` SHALL NOT contain `OPENAI_API_KEY`

#### Scenario: Passthrough cannot re-add a key to a subscription lane
- **WHEN** `REVIEW_DISPATCH_ENV_PASSTHROUGH=XAI_API_KEY` is set and `grok-local` declares `auth: subscription`
- **THEN** the environment built for `grok-local` SHALL NOT contain `XAI_API_KEY`

#### Scenario: An API-key lane without its key cannot dispatch
- **WHEN** a CLI lane declares `auth: api_key` and `api_key_env: ANTHROPIC_API_KEY`, and that variable is unset
- **THEN** `can_dispatch` SHALL return false for every mode

#### Scenario: An API-key lane receives only its own key
- **WHEN** `pi-local` declares `auth: api_key` with `api_key_env: OPENROUTER_API_KEY`, and both `OPENROUTER_API_KEY` and `OPENAI_API_KEY` are set
- **THEN** the environment built for `pi-local` SHALL contain `OPENROUTER_API_KEY` and SHALL NOT contain `OPENAI_API_KEY`

### Requirement: Probe Auth Follows Lane Credential

For a CLI lane declaring `auth: api_key`, the tiered probe's L2 SHALL be `auth_ok` when the lane's
declared `api_key_env` variable is set and non-empty and `auth_failed` otherwise, and SHALL NOT run
the lane's `auth_status_args` or inspect its `credential_files`. The probe SHALL NOT print, log,
cache, or return the variable's value. Lanes declaring `subscription` or `none` SHALL keep the
existing L2 method.

#### Scenario: An API-key lane is auth_ok on key presence alone
- **WHEN** a lane declares `auth: api_key`, its key variable is set, and its `auth_status_args` command would exit 1
- **THEN** the probe SHALL report L2 `auth_ok` and SHALL NOT have run the status command

#### Scenario: An API-key lane without its key fails L2
- **WHEN** a lane declares `auth: api_key` and its key variable is unset
- **THEN** the probe SHALL report L2 `auth_failed`

#### Scenario: The key value is not disclosed
- **WHEN** the key variable holds `sk-test-SENTINEL-1234567890` and the probe runs with `--json`
- **THEN** the sentinel SHALL NOT appear in stdout, stderr, or the probe cache file

### Requirement: Manual Handoff for Policy-Excluded Lanes

`review_dispatcher.py` SHALL accept `--handoff`. When set, for each lane excluded with reason
`policy_subscription_headless_denied` it SHALL write `handoffs/<agent_id>-<mode>.md` under the
change or output directory containing the full prompt, the exact command a human would run, the findings
schema the output must satisfy, and the path to save the output to. It SHALL NOT start the lane's CLI. A handoff
SHALL NOT count toward quorum and SHALL NOT appear as a reviewer result; the manifest SHALL list
written handoffs under `handoffs` as `{vendor, mode, path}`. Without `--handoff` no handoff file
SHALL be written.

#### Scenario: A handoff file is written for a denied lane
- **WHEN** `--handoff` is set and `claude-local` is excluded by policy for mode `review`
- **THEN** `handoffs/claude-local-review.md` SHALL exist and contain the prompt and the `claude` command line
- **AND** no `claude` subprocess SHALL have been started

#### Scenario: A handoff does not satisfy quorum
- **WHEN** `--handoff` is set, one lane dispatches successfully, one handoff is written, and `min_quorum` is 2
- **THEN** the round SHALL be reported below quorum

#### Scenario: No handoff without the flag
- **WHEN** `--handoff` is not set and a lane is excluded by policy
- **THEN** no file SHALL be written under `handoffs/`

### Requirement: Advisory Ingestion of Manual Handoff Results

`review_dispatcher.py` SHALL accept `--ingest-handoff <result-file> --vendor <agent_id>`. The file
SHALL be validated against the review findings schema and rejected, with a non-zero exit and no
findings stored, when it is invalid, when no handoff was written for that lane in the current
round, or when it names a different round. Accepted findings SHALL be stored with
`advisory: true` and `source: "manual_handoff"` and SHALL keep their vendor attribution. Advisory
findings SHALL be presented with the round's findings and SHALL be excluded from quorum, from the
reviewer count, and from consensus agreement counts.

#### Scenario: A valid handoff result is ingested as advisory
- **WHEN** a handoff was written for `claude-local` in the current round and `--ingest-handoff` is given a schema-valid result for it
- **THEN** its findings SHALL be stored with `advisory: true`, `source: "manual_handoff"`, and vendor `claude-local`

#### Scenario: Ingested findings do not satisfy quorum
- **WHEN** one lane dispatched successfully, one handoff result was ingested, and `min_quorum` is 2
- **THEN** the round SHALL be reported below quorum

#### Scenario: An advisory finding does not raise agreement
- **WHEN** one dispatched reviewer and one ingested handoff report the same finding
- **THEN** the consensus synthesizer SHALL report that finding with an agreement count of 1 and list the handoff as advisory corroboration

#### Scenario: An invalid result is rejected
- **WHEN** `--ingest-handoff` is given a file that fails schema validation
- **THEN** the command SHALL exit non-zero and store no findings

#### Scenario: A result without a matching handoff is rejected
- **WHEN** `--ingest-handoff` names a lane for which no handoff was written in the current round
- **THEN** the command SHALL exit non-zero and store no findings

## MODIFIED Requirements

### Requirement: OpenAI-Compatible Dispatcher Discovery

The review dispatcher SHALL construct an OpenAI-compatible adapter for configured `local` or
`openrouter` endpoints with a `base_url` after CLI and SDK discovery. A usable CLI SHALL retain
precedence over the endpoint adapter for the same agent, except that a CLI lane excluded by the
*Subscription Headless Dispatch Gate* is not usable and SHALL NOT take precedence.

#### Scenario: Endpoint-only agent is discoverable

- **WHEN** dispatch configuration contains a local/OpenRouter endpoint with no CLI or SDK block
- **THEN** review discovery SHALL return an OpenAI-compatible reviewer for that endpoint

#### Scenario: CLI retains precedence

- **WHEN** an agent has both a usable CLI and an OpenAI-compatible endpoint
- **THEN** review discovery SHALL select the CLI tier first

#### Scenario: A policy-excluded CLI yields to the endpoint

- **WHEN** a vendor has a `subscription` CLI lane excluded by policy and an OpenAI-compatible endpoint that can dispatch
- **THEN** review discovery SHALL select the OpenAI-compatible tier for that vendor
