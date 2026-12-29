# Tasks: add-headless-auth-policy

> Change ID: `add-headless-auth-policy`
> Tests are written before the code they cover. Test trees: `skills/tests/parallel-infrastructure/`,
> `skills/tests/quick-task/`, `agent-coordinator/tests/`.

## 1. Terms review and decision record

- [x] 1.1 Read the current consumer terms and CLI documentation for Anthropic, Google, OpenAI and xAI; record per vendor the clause relied on, its URL and the date read, and the resulting allow/deny decision.
  - Done 2026-12-14 and recorded in `design.md` ("Terms review"); allow list decided by the maintainer the same day. Not read, and not relied on: xAI consumer and subscription terms, Codex non-interactive docs.
  - Requirement: Declarative Lane Auth and Subscription Headless Policy (supplies `basis`/`reviewed`)
  - Files: `openspec/changes/add-headless-auth-policy/design.md`, `openspec/changes/add-headless-auth-policy/session-log.md` (`docs/decisions/` is generated from session-log entries by `make decisions`)
  - Dependencies: none

## 2. Registry schema and configuration

- [ ] 2.1 Tests: `cli.auth` required and enum-checked; `api_key` needs `api_key_env` and non-empty `vendor_credentials`; allow-entry validation (basis, reviewed, unknown vendor, duplicate, undeclared mode, non-positive `max_parallel`); `get_dispatch_configs()` carries `auth` and the allow list.
  - Requirement: Declarative Lane Auth and Subscription Headless Policy
  - **Spec scenarios**: agent-identity.1 (A cli block without auth is rejected at load), agent-identity.2 (An api_key lane without a key variable is rejected), agent-identity.3 (An allow entry without a basis is rejected), agent-identity.4 (An allow entry for an unknown vendor is rejected), agent-identity.5 (An allow entry naming an undeclared mode is rejected), agent-identity.6 (A non-positive concurrency cap is rejected), agent-identity.7 (Dispatch configs carry auth and the allow list), agent-identity.8 (Declaring lane auth grants no credentials)
  - Files: `agent-coordinator/tests/test_agents_config_headless_auth.py`
  - Dependencies: none
- [ ] 2.2 Implement schema, `CliConfig.auth`, `validate` rules and dispatch-config projection.
  - Requirement: Declarative Lane Auth and Subscription Headless Policy
  - Files: `agent-coordinator/src/agents_config.py`
  - Dependencies: 2.1
- [ ] 2.3 Add `auth` to all eight `cli` blocks (`pi-local`: `api_key`; `ocr-local`: `none`; the rest `subscription`) and add `policies.subscription_headless` with the four allow entries from `design.md` D3 (`antigravity` limited to `modes: [review, quick]`).
  - Requirement: Declarative Lane Auth and Subscription Headless Policy
  - Files: `agent-coordinator/agents.yaml`
  - Dependencies: 2.2

## 3. Dispatcher gate, environment and probe

- [ ] 3.1 Tests: gate scenarios (fall-through to SDK, skip, allowed lane, mode outside the entry, missing `auth`, env bypass attempt, `--check-vendors` count, OpenAI-compatible precedence).
  - Requirement: Subscription Headless Dispatch Gate; OpenAI-Compatible Dispatcher Discovery
  - **Spec scenarios**: parallel-infrastructure.1 (A denied subscription lane falls through to the vendor's SDK lane), parallel-infrastructure.2 (A denied vendor with no metered lane is skipped), parallel-infrastructure.3 (An allowed subscription lane is selected as before), parallel-infrastructure.4 (An allowed vendor is denied for a mode outside its entry), parallel-infrastructure.5 (A lane with no auth value is denied), parallel-infrastructure.6 (The gate cannot be bypassed from the environment), parallel-infrastructure.7 (Check-vendors does not count a policy-excluded lane), parallel-infrastructure.29 (Endpoint-only agent is discoverable), parallel-infrastructure.30 (CLI retains precedence), parallel-infrastructure.31 (A policy-excluded CLI yields to the endpoint)
  - Files: `skills/tests/parallel-infrastructure/test_headless_auth_gate.py`
  - Dependencies: none
- [ ] 3.2 Implement the gate as a pre-filter in `discover_reviewers`, exclusion recording, manifest `excluded_lanes`, and `--check-vendors` reason.
  - Requirement: Subscription Headless Dispatch Gate; OpenAI-Compatible Dispatcher Discovery
  - Files: `skills/parallel-infrastructure/scripts/review_dispatcher.py`
  - Dependencies: 2.2, 3.1
- [ ] 3.3 Tests: environment isolation per `auth` (subscription strips keys, passthrough cannot re-add, `api_key` lane needs and receives only its key).
  - Requirement: Credential Isolation by Lane Auth
  - **Spec scenarios**: parallel-infrastructure.14 (A subscription lane never receives an API key), parallel-infrastructure.15 (Passthrough cannot re-add a key to a subscription lane), parallel-infrastructure.16 (An API-key lane without its key cannot dispatch), parallel-infrastructure.17 (An API-key lane receives only its own key)
  - Files: `skills/tests/parallel-infrastructure/test_vendor_env_scrub.py`
  - Dependencies: none
- [ ] 3.4 Implement `vendor_subprocess_env` isolation and the `can_dispatch` key check.
  - Requirement: Credential Isolation by Lane Auth
  - Files: `skills/parallel-infrastructure/scripts/review_dispatcher.py`
  - Dependencies: 3.2, 3.3
- [ ] 3.5 Tests then implementation: L2 by key presence for `api_key` lanes, no status command, no value disclosure.
  - Requirement: Probe Auth Follows Lane Credential
  - **Spec scenarios**: parallel-infrastructure.18 (An API-key lane is auth_ok on key presence alone), parallel-infrastructure.19 (An API-key lane without its key fails L2), parallel-infrastructure.20 (The key value is not disclosed)
  - Files: `skills/tests/parallel-infrastructure/test_vendor_probe.py`, `skills/parallel-infrastructure/scripts/vendor_probe.py`
  - Dependencies: 2.2
- [ ] 3.6 Tests then implementation: `--handoff` file contents, no subprocess, manifest `handoffs`, quorum unaffected.
  - Requirement: Manual Handoff for Policy-Excluded Lanes
  - **Spec scenarios**: parallel-infrastructure.21 (A handoff file is written for a denied lane), parallel-infrastructure.22 (A handoff does not satisfy quorum), parallel-infrastructure.23 (No handoff without the flag)
  - Files: `skills/tests/parallel-infrastructure/test_headless_handoff.py`, `skills/parallel-infrastructure/scripts/review_dispatcher.py`
  - Dependencies: 3.4
- [ ] 3.7 Tests then implementation: `--ingest-handoff` validation, round and lane matching, `advisory`/`source` marking, exclusion from quorum, reviewer count and agreement counts.
  - Requirement: Advisory Ingestion of Manual Handoff Results
  - **Spec scenarios**: parallel-infrastructure.24 (A valid handoff result is ingested as advisory), parallel-infrastructure.25 (Ingested findings do not satisfy quorum), parallel-infrastructure.26 (An advisory finding does not raise agreement), parallel-infrastructure.27 (An invalid result is rejected), parallel-infrastructure.28 (A result without a matching handoff is rejected)
  - Files: `skills/tests/parallel-infrastructure/test_headless_handoff.py`, `skills/parallel-infrastructure/scripts/review_dispatcher.py`, `skills/parallel-infrastructure/scripts/consensus_synthesizer.py`
  - Dependencies: 3.6
- [ ] 3.8 Test: a work-queue claim from a manually started session of a denied vendor is unaffected by the policy.
  - Requirement: Subscription Headless Dispatch Gate (scenario: manually started session)
  - **Spec scenarios**: parallel-infrastructure.8 (A manually started subscription session is unaffected)
  - Files: `agent-coordinator/tests/test_agents_config_headless_auth.py`
  - Dependencies: 2.2
- [ ] 3.9 Tests then implementation: machine-wide per-vendor slots for subscription lanes (serialisation across processes, timeout failure without running, release on crash, raised cap, API-key lanes uncapped, no probe-cache or circuit-breaker effect).
  - Requirement: Subscription Lane Concurrency Cap
  - **Spec scenarios**: parallel-infrastructure.9 (A second concurrent dispatch waits for the first), parallel-infrastructure.10 (A dispatch that cannot get a slot in time fails without running), parallel-infrastructure.11 (A crashed holder releases its slot), parallel-infrastructure.12 (A raised cap admits that many processes), parallel-infrastructure.13 (API-key lanes are not capped)
  - Files: `skills/tests/parallel-infrastructure/test_subscription_slots.py`, `skills/parallel-infrastructure/scripts/subscription_slots.py`, `skills/parallel-infrastructure/scripts/review_dispatcher.py`
  - Dependencies: 3.4

## 4. Metered lanes (optional; needed only if a vendor is later removed from the allow list)

- [ ] 4.1 Add `google` to `credential_vendors` and an `antigravity-remote` agent with an `sdk` block (`google` package); cover with a registry test and a `_call_google` dispatch test using an injected client.
  - Requirement: Subscription Headless Dispatch Gate (scenario: denied lane falls through to SDK)
  - **Spec scenarios**: parallel-infrastructure.1 (A denied subscription lane falls through to the vendor's SDK lane)
  - Files: `agent-coordinator/agents.yaml`, `agent-coordinator/tests/test_agents_config_headless_auth.py`, `skills/tests/parallel-infrastructure/test_headless_auth_gate.py`
  - Dependencies: 2.3, 3.2
- [ ] 4.2 Refresh `claude-remote`'s SDK model and fallbacks to current model IDs and confirm it is selected when `claude-local` is denied.
  - Requirement: Subscription Headless Dispatch Gate
  - Files: `agent-coordinator/agents.yaml`
  - Dependencies: 4.1
- [ ] 4.3 Empirical probe: with a stored `claude` login present and `ANTHROPIC_API_KEY` set, determine which credential `claude --print` uses. Record the finding in `design.md`. Add a `claude-api-local` lane (`auth: api_key`) only if the key is used.
  - Requirement: Credential Isolation by Lane Auth
  - Files: `openspec/changes/add-headless-auth-policy/design.md`, `agent-coordinator/agents.yaml`
  - Dependencies: 4.2
## 5. Vendor UX

- [ ] 5.1 Tests then implementation: `vendor_health.py` reports `auth`, per-mode `headless_dispatch`, `max_parallel`, replacement route and stale-review warning, in table and `--json`.
  - Requirement: Headless Auth Policy Reporting; Health Check Dimensions
  - **Spec scenarios**: vendor-ux.1 (A denied lane is reported with its replacement), vendor-ux.2 (A denied vendor with no replacement is reported as having no headless route), vendor-ux.3 (A mode-limited allowance is reported per mode), vendor-ux.4 (A stale terms review produces a warning only), vendor-ux.8 (Health check verifies all dimensions), vendor-ux.9 (A lane denied by policy is not reported as a dispatchable mode)
  - Files: `skills/tests/parallel-infrastructure/test_vendor_health.py`, `skills/parallel-infrastructure/scripts/vendor_health.py`
  - Dependencies: 3.2
- [ ] 5.2 Tests then implementation: `/quick-task` refuses a named denied lane, supports `--handoff`, and skips denied lanes by default.
  - Requirement: Quick Task Honors Headless Auth Policy
  - **Spec scenarios**: vendor-ux.5 (An explicitly named denied vendor is refused), vendor-ux.6 (Handoff for a named denied vendor), vendor-ux.7 (Default selection skips denied lanes)
  - Files: `skills/tests/quick-task/test_quick_task_headless_policy.py`, `skills/quick-task/scripts/quick_task.py`
  - Dependencies: 3.6
- [ ] 5.3 Update skill instructions for the new report columns, the refusal message and `--handoff`.
  - Requirement: Headless Auth Policy Reporting; Quick Task Honors Headless Auth Policy
  - Files: `skills/quick-task/SKILL.md`, `skills/vendor-status/SKILL.md`
  - Dependencies: 5.1, 5.2

## 6. Documentation and rollout

- [ ] 6.1 Document the operating model (interactive on subscription, automated on allowed CLIs / API keys / gateway, manual handoff with advisory ingestion, manually started sessions outside the gate) and, only if section 4 is implemented, extend the data-sharing grant to name the Anthropic and Google APIs.
  - Requirement: Manual Handoff for Policy-Excluded Lanes
  - Files: `docs/guides/workflow.md`, `AGENTS.md`
  - Dependencies: 5.3
- [ ] 6.2 Run `openspec validate add-headless-auth-policy --strict`, both test suites, `ruff` and `mypy`; run `/vendor-status` on the workstation and confirm quorum with the final allow list.
  - Requirement: Subscription Headless Dispatch Gate
  - **Spec scenarios**: parallel-infrastructure.3 (An allowed subscription lane is selected as before), parallel-infrastructure.7 (Check-vendors does not count a policy-excluded lane)
  - Files: none
  - Dependencies: 1.1, 2.1, 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 4.1, 4.2, 4.3, 5.1, 5.2, 5.3, 6.1
