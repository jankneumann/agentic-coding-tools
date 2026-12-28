# Add headless auth policy for vendor dispatch

> Change ID: `add-headless-auth-policy`
> Status: Draft (proposal, design, spec deltas, tasks; terms review and maintainer decisions recorded 2026-12-14; not yet run through plan review)
> Created: 2026-11-20
> Effort: M
> Layers: Execution (dispatcher, probe, quick-task), Trust (agents.yaml policy), Governance (decision record)

## Why

Review and quick-task dispatch selects one route per vendor in the order
local CLI → SDK → OpenAI-compatible endpoint → skip
(`skills/parallel-infrastructure/scripts/review_dispatcher.py`, `discover_reviewers`).
A logged-in vendor CLI therefore always wins, and every vendor CLI lane in
`agent-coordinator/agents.yaml` except `pi-local` authenticates with the maintainer's
flat-rate consumer subscription. The effect is that an orchestrating agent
shells out to `claude --print`, `agy --prompt`, `codex exec` and `grok --prompt-file`
on subscription credentials, unattended and in parallel.

A terms review on 2026-12-14 (`design.md`, "Terms review") read each vendor's primary
sources for this pattern. Rows marked † rest partly on pages that could not be fetched
and still need confirming (now only the Codex non-interactive docs).

| Vendor | Headless official CLI on the maintainer's own subscription, spawned by an orchestrator |
|---|---|
| Anthropic (`claude`) | Documented and metered against the plan; limits "assume ordinary, individual usage" |
| Google (`agy`) | Expressly permitted, including "as a tool or subagent from another harness"; not as a "raw model proxy for an external agent loop" |
| OpenAI (`codex`) † | OpenAI publishes a Claude Code plugin doing this on a ChatGPT sign-in; Terms of Use bar programmatic extraction of Output in general terms; Codex docs not read |
| xAI (`grok`) | Headless use on a cached login is documented; the acceptable use policy bars "unauthorized automated or non-human means" and "using bots to access" |

No vendor's text, as read, prohibits the pattern for individual use, so the summary
that prompted this change overstated the restriction. Three things remain true and
are what this change addresses:

- **The position is unstable.** Google's wording reportedly reversed within two months
  before settling on the current text,
  Anthropic has announced and paused a change to how `claude -p` is metered, and
  suspensions are reported even where the text permits the use.
- **The repository cannot express any of it.** Nothing in `agents.yaml` says which
  credential a CLI lane uses, nothing records why unattended subscription use of a
  vendor is considered acceptable or when that was last checked, and a vendor cannot be
  switched to its API key without editing lane definitions.
- **Credentials can cross silently.** A vendor CLI is handed every variable with its
  vendor prefix, so whether a run bills the subscription or the API depends on what
  happens to be exported.

Account suspension on a primary subscription is costly and hard to reverse, so a new
subscription lane should be denied until someone records a basis for allowing it.

## What Changes

1. **Declare the credential each CLI lane uses.** Every `cli` block gains a required
   `auth` field: `subscription`, `api_key`, or `none`.
2. **Declare where unattended subscription use is allowed.** A new
   `policies.subscription_headless` block lists the `policy_vendor`s allowed to be
   dispatched headlessly on a subscription, each with a `basis` and a `reviewed` date.
   Anything not listed is denied. An entry may restrict the allowance to named
   dispatch modes and sets a concurrency cap. Initial allow list (maintainer decision
   2026-12-14): `claude`, `codex`, `grok`, and `antigravity` for `review` and `quick`
   modes only.
3. **Gate discovery on the policy.** `discover_reviewers` never selects a
   `subscription` CLI lane whose vendor is not allowed. It falls through to that
   vendor's API-key lanes (SDK, API-key CLI, OpenAI-compatible) or skips the vendor.
   It never falls back to the subscription CLI. With the initial allow list the only
   lane-mode that stops dispatching is `antigravity-local` in `alternative`
   (implementer) mode. **BREAKING** for that mode.
4. **Isolate credentials in the subprocess environment.** A `subscription` lane's
   environment has the vendor's API-key variables removed, so a subscription run cannot
   silently bill the API. An `api_key` lane requires its declared key and fails closed
   without it.
5. **Cap concurrency on subscription lanes.** At most `max_parallel` (default 1)
   dispatcher-started processes per vendor run at once on a subscription login, across
   all dispatcher processes on the machine.
6. **Keep a metered route ready.** Claude keeps its existing `claude-remote` SDK lane.
   A Gemini SDK lane and an API-key Claude CLI lane are optional follow-ups (tasks
   4.1–4.3), needed only if a vendor is later removed from the allow list.
7. **Offer a manual handoff for denied lanes.** `--handoff` writes the prompt and the
   exact command to a file for the human to run in their own terminal.
   `--ingest-handoff` reads the result back as advisory findings. Neither the handoff
   nor its ingested findings count toward quorum.
8. **Make the policy visible.** `vendor_health.py`, `/vendor-status`,
   `--check-vendors` and the review manifest report each lane's `auth` and, for a
   policy exclusion, the reason `policy_subscription_headless_denied`.

The intended operating model after this change:

| Use | Route |
|---|---|
| Human starts and steers a plan | Claude Code or Gemini/Antigravity CLI or app, interactive, on subscription |
| Host-native sub-agents (`Agent(...)`) | Unchanged; inside the vendor's own product |
| Automated review / quick-task fan-out | Claude, Codex, Grok and Antigravity CLIs on subscription, one process per vendor at a time; pi and OpenAI-compatible lanes via OpenRouter |
| Automated implementer (`alternative`) dispatch | As above, except Antigravity, which is denied in that mode |
| A vendor later removed from the allow list | Its API-key lane, or a manual handoff |
| Long-running subscription work | A session the human starts by hand (including a queue worker), outside the gate |

## Non-Goals

- No runtime override (environment variable or flag) that re-enables a denied
  subscription lane. The policy changes only by editing `agents.yaml`.
- No change to host-native sub-agent dispatch.
- Long-running subscription CLI sessions that a human starts by hand, including
  coordinator work-queue workers, are outside the gate (maintainer decision
  2026-12-10). The gate covers only vendor CLI processes the dispatcher itself starts.
- No token- or quota-based throttle. The existing quota-window throttle (model-routing
  decision D4) is unchanged; this change adds only a process-concurrency cap.
- No new cost table. Metered Claude/Gemini spend is recorded by the usage ledger from
  `add-model-usage-ledger`; this change only depends on it.

## Impact

Affected specs (one delta file each):

- `parallel-infrastructure` — `specs/parallel-infrastructure/spec.md`
- `agent-identity` — `specs/agent-identity/spec.md`
- `vendor-ux` — `specs/vendor-ux/spec.md`

Affected code:

- `agent-coordinator/agents.yaml`, `agent-coordinator/src/agents_config.py`
- `skills/parallel-infrastructure/scripts/review_dispatcher.py`, `vendor_probe.py`,
  `vendor_health.py`, `consensus_synthesizer.py`, new `subscription_slots.py`
- `skills/quick-task/scripts/quick_task.py`, `skills/quick-task/SKILL.md`,
  `skills/vendor-status/SKILL.md`
- `docs/guides/workflow.md`; `AGENTS.md` only if the optional metered lanes are added
  (the data-sharing grant would then need to name the Anthropic and Google APIs)

Related active changes:

- `openrouter-review-lane` — complementary; supplies non-CLI reviewer lanes that keep
  quorum if a vendor's subscription lane is later denied. Both touch
  `discover_reviewers`; land sequentially.
- `add-live-vendor-capability-and-cost-registry` — `GET /vendors` should project the
  new `auth` field; additive.
- `add-dispatch-sandbox-enforcement`, `make-the-orchestrator-obey-the-router` — touch
  the dispatch path; no semantic conflict.
- `add-model-usage-ledger` — dependency for metered-spend visibility only.

## Quorum effect

None with the initial allow list: every lane that reviews today still reviews. If a
vendor is later removed from the list, its SDK lane (when a key is provisioned), `pi`
and the OpenAI-compatible lanes remain, and `--check-vendors` fails below quorum as it
does today.

## Rollback

The gate is driven entirely by `agents.yaml`. To roll back behaviour without reverting
code, add the vendor to `policies.subscription_headless.allow`. To roll back fully,
revert the change; the `auth` field is additive and ignored by older dispatchers.
