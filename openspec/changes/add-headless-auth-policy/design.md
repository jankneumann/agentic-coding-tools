# Design: add-headless-auth-policy

## Context

`discover_reviewers` deduplicates by vendor and picks the first available tier:
CLI (transport `mcp`), SDK, OpenAI-compatible, skip. `vendor_subprocess_env` passes a
vendor CLI every variable with the vendor's prefix (`ANTHROPIC_`, `OPENAI_`, `GEMINI_`,
`GOOGLE_`, `XAI_`), so whether a CLI run bills the subscription or the API depends on
what happens to be exported. Nothing records which was used.

Current lanes and the credential they use today:

| Lane | Route | Credential |
|---|---|---|
| `claude-local` | `claude --print` | subscription login |
| `claude-remote` | `anthropic` SDK | `ANTHROPIC_API_KEY` |
| `codex-local` | `codex exec` | subscription login |
| `codex-remote` | `openai` SDK | `OPENAI_API_KEY` |
| `antigravity-local` | `agy --prompt` | subscription login |
| `grok-local` | `grok --prompt-file` | subscription login |
| `pi-local` | `pi -p --provider openrouter` | `OPENROUTER_API_KEY` |
| `ocr-local` | `ocr_adapter.py` | its own LLM endpoint config |

## Terms review (2026-12-14)

Task 1.1, first pass. Each vendor's primary sources were read for one pattern: an
orchestrator spawns the official, unmodified CLI headlessly on the maintainer's own
consumer login, with no token extraction. "Read" means the text was fetched and quoted
verbatim. "Snippet" means only a search-result excerpt or a secondhand quote was
available, because the host is blocked by the cloud session's network policy; those
rows must be confirmed against the live page before they are relied on.

The earlier LLM-generated summary that prompted this change is superseded by this
section. It overstated the Anthropic position and reflected Google wording that was
reportedly replaced on 2026-12-01.

### Anthropic (`claude`) — ambiguous, leaning permitted for individual use

| Source | Status | Text relied on |
|---|---|---|
| [Consumer Terms](https://www.anthropic.com/legal/consumer-terms), effective 2025-10-08, s.3 | Read | "Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it, to access the Services through automated or non-human means, whether through a bot, script, or otherwise." |
| [Claude Code authentication docs](https://code.claude.com/docs/en/authentication) | Read | "For CI pipelines, scripts, or other environments where interactive browser login isn't available, generate a one-year OAuth token with `claude setup-token`" … "This token authenticates with your Claude subscription" |
| [Help centre: Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), 2026-10-30 | Read | "when you're signed in with your Claude plan, the Claude Agent SDK and claude -p still draw from your subscription limits" |
| [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) | Read | "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK." Prohibitions are addressed to third-party developers who "route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users". |
| [Headless docs](https://code.claude.com/docs/en/headless) | Read | "`--bare` is the recommended mode for scripted and SDK calls … and will become the default for `-p` in a future release"; bare mode "doesn't use your subscription login". |

Reading: scripted `claude -p` on a plan sign-in is documented and metered against the
plan. That it satisfies the Consumer Terms' "explicitly permit" carve-out is an
inference; no page links the two. The undefined limit is "ordinary, individual usage",
so volume and unattended fan-out are where the risk sits. Separately, if `--bare`
becomes the default for `-p`, the `claude-local` lane will stop using the subscription
login unless its arguments opt out, which task 4.3 must account for.

### Google (`agy`; Gemini CLI no longer serves consumer plans) — expressly permitted, with a stated boundary

| Source | Status | Text relied on |
|---|---|---|
| [Gemini CLI README](https://github.com/google-gemini/gemini-cli/blob/main/README.md) | Read | "No free tier or Google AI plans: Free individual access and Google AI Pro / Ultra (Google One) moved to Antigravity CLI on June 18, 2026" |
| [Gemini CLI terms notice](https://github.com/google-gemini/gemini-cli/blob/main/docs/resources/tos-privacy.md), clause added 2026-02-27 | Read | "Directly accessing the services powering Gemini CLI … using third-party software, tools, or services (for example, using OpenClaw with Gemini CLI OAuth) is a violation of applicable terms and policies." |
| [Antigravity terms](https://antigravity.google/terms), read 2026-12-14 (page shows no date; revision reportedly 2026-12-01) | Read | "Do not abuse, harm, interfere with, or disrupt the Service. This includes … (a) using entitlements or credentials (such as OAuth tokens) provided by the Antigravity service directly within third-party software, tools, or services outside the official Antigravity runtime; (b) modifying or bypassing the Antigravity runtime, or repurposing the Antigravity harness to act as a raw model proxy for an external agent loop or inference backend; or (c) sharing, pooling, or reselling individual entitlements across multiple users. However, running the unmodified Antigravity harness through its supported interfaces—such as wrapping it with a third-party user interface (e.g., via agent client protocol), calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode, or configuring it through supported customization and extension mechanisms … —is permitted. Violations may result in suspension of your Antigravity access with an appeal path for re-enablement. This will have no impact on your broader Google account." |
| [Antigravity FAQ](https://antigravity.google/docs/faq), read 2026-12-14 | Read | "Yes, running the unmodified Antigravity CLI in headless mode (agy -p)—including calling it as a tool or subagent from another harness—is permitted under our Terms of Service. However, repurposing the Antigravity harness as a raw model proxy for an external agent loop or sharing, pooling, or reselling individual entitlements across multiple users is not permitted." |
| Antigravity FAQ, earlier wording | Snippet | "Wrapping agy inside third-party coding agents or applications, or automating account rotation, is not supported under consumer plans." |
| Google AI developer forum threads [211789](https://discuss.ai.google.dev/t/appeal-antigravity-403-tos-violation-since-dec-5-usage-was-unmodified-agy-p-now-explicitly-permitted/211789), [212134](https://discuss.ai.google.dev/t/account-suspended-for-terms-of-service-violation-after-a-day-of-headless-agy-p-use-can-anyone-see-what-i-did-wrong/212134) | Snippet | Users report 403 terms suspensions in December 2026 while claiming unmodified `agy -p` use. Causes unconfirmed. |

Reading: a discrete review or quick-task dispatch to the unmodified `agy` is expressly
permitted, and this is the clearest permission of the four vendors. Using `agy` as the
inference backend for another agent's loop is expressly not. The stated sanction is
suspension of Antigravity access only, with an appeal path. The earlier wording and
the December suspension reports remain snippet-only.

### OpenAI (`codex`) — leaning permitted; terms read, Codex docs not

| Source | Status | Text relied on |
|---|---|---|
| [openai/codex-plugin-cc README](https://github.com/openai/codex-plugin-cc) | Read | "Use Codex from inside Claude Code for code reviews or to delegate tasks to Codex." Requirements: "ChatGPT subscription (incl. Free) or OpenAI API key. Usage will contribute to your Codex usage limits." It warns that its review gate "may drain usage limits quickly. Only enable it when you plan to actively monitor the session." |
| [openai/codex README](https://github.com/openai/codex) | Read | "We recommend signing into your ChatGPT account to use Codex as part of your Plus, Pro, Business, Edu, or Enterprise plan." |
| [Codex non-interactive docs](https://developers.openai.com/codex/noninteractive) (now redirects to `learn.chatgpt.com`, not reachable from the cloud session) | Snippet | Reportedly has a section "Use ChatGPT-managed auth in CI/CD (advanced)" and recommends API keys as the default for automation. |
| [Terms of Use](https://openai.com/policies/terms-of-use/), effective 2026-01-01 | Read | Under "What you cannot do": "Automatically or programmatically extract data or Output (defined below)." and "Interfere with or disrupt our Services, including circumvent any rate limits or restrictions or bypass any protective measures or safety mitigations we put on our Services." The page does not mention Codex, `codex exec` or sign-in method. |
| [Help centre: Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), read 2026-12-14 | Read | Describes plan usage windows and "fair-use limits". Says nothing about scripted, non-interactive or third-party-driven use. |

Reading: OpenAI publishes an integration of this exact cross-vendor pattern on a
ChatGPT sign-in, though through the Codex app server and not `codex exec`, and with
monitoring advised. This supports the maintainer's 2026-12-10 decision to keep `codex`
allowed. The Terms of Use clause on programmatic extraction of Output is general and is
not tied to Codex by any text read; how OpenAI applies it to `codex exec` is unknown.

### xAI (`grok`, product name Grok Build) — documented; policy turns on "unauthorized"

| Source | Status | Text relied on |
|---|---|---|
| [grok-build headless guide](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/14-headless-mode.md) | Read | "Use it to automate tasks, script workflows, build integrations, and parse output programmatically." Headless authentication lists `XAI_API_KEY`, device-code login and browser login; "If you've previously logged in, cached credentials are used automatically." |
| [grok-build authentication guide](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/02-authentication.md) | Read | "For CI/CD, automation, or environments without browser access, use an API key from console.x.ai" … "If you have already signed in interactively, the stored session token takes precedence." |
| [Announcement](https://x.ai/news/grok-build-cli), reportedly 2026-05-25 | Snippet | "Now in early beta for all SuperGrok and X Premium Plus subscribers." |
| [Acceptable Use Policy](https://x.ai/legal/acceptable-use-policy), titled "SpaceX Super Intelligence Acceptable Use Policy", effective 2026-08-14 | Supplied by the maintainer 2026-12-14 (pasted text; `x.ai` blocks automated clients) | Lists as prohibited: "Accessing the Services through unauthorized automated or non-human means, whether through a bot, script, or otherwise"; "Modifying, copying, translating, leasing, selling, reselling, distributing, distilling, manipulating, using bots to access, reverse engineer, decompile, disassemble or otherwise seek to obtain the source code of our Service"; "Scraping, harvesting or reselling any Input or Output, or distilling model data or Outputs"; "circumventing any rate limits or restrictions or protective measures and safety mitigations". The text does not mention Grok Build, headless mode, or subscription plans. |

Reading: the bar is on *unauthorized* automated access. xAI's own CLI documentation
describes scripted headless use on a cached login, which is a reasonable basis for
treating that use as authorized, but no text read says so in those words. The "using
bots to access" phrase sits in a list about obtaining source code and its scope is
unclear. The consumer and subscription terms were not read.

### Consequences for this change

1. No vendor's primary text, as read, prohibits the pattern for an individual's own
   use. The original premise that Anthropic and Google restrict it is not supported as
   stated. Every vendor steers automation toward API keys without requiring them.
2. The mechanism is still warranted. Terms moved for at least one vendor twice in a
   year, enforcement is reported even where text permits, and today the repository
   cannot record which credential a lane uses or why its use is considered acceptable.
3. The common limit is volume, not the act of spawning: "ordinary, individual usage"
   (Anthropic), "drain usage limits" with monitoring advised (OpenAI), "raw model
   proxy" (Google), "circumventing any rate limits" (xAI). See D10.
4. The allow list was decided by the maintainer on 2026-12-14; see D3.

Still unread: the xAI consumer and subscription terms, the xAI announcement (now on
`grok.com`), and the Codex non-interactive and authentication docs (now on
`learn.chatgpt.com`). None is relied on for an allow entry.

## Decisions

### D1 — Separate the fact (lane credential) from the policy (where it is allowed)

`cli.auth` states what credential a lane uses. `policies.subscription_headless.allow`
states for which vendors unattended subscription use is acceptable. The gate is
derived: a lane is denied when `auth == subscription` and its `policy_vendor` is not
allowed.

*Alternative: one per-lane field `headless_auth: subscription | api_key | never`.*
Rejected. It mixes a fact with a judgement, and a new lane copied from an existing one
would inherit "allowed" silently. With D1 a new subscription lane is denied until
someone adds its vendor to the allow list with a stated basis.

*Alternative: hard-code the vendor list in the dispatcher.* Rejected; the reading of
terms changes more often than the code should.

### D2 — Fail closed everywhere

- `auth` is required on every `cli` block; `agents_config.validate` rejects a missing
  value.
- A dispatch payload without `auth` (older coordinator) is treated as `subscription`.
- A missing `policies.subscription_headless` block means an empty allow list.
- No environment variable or CLI flag overrides the gate.

*Alternative: `AGENTIC_ALLOW_SUBSCRIPTION_HEADLESS=1` escape hatch.* Rejected. The
failure being prevented is an account suspension; an override that an agent can set in
its own shell defeats the point.

### D3 — Allow entries carry their justification

```yaml
policies:
  subscription_headless:
    review_after_days: 180
    allow:
      - vendor: claude
        basis: "Vendor docs: subscription token 'for CI pipelines and scripts' (code.claude.com/docs/en/authentication); claude -p on a plan sign-in draws from plan limits (support.claude.com article 15036540). Limit: 'ordinary, individual usage'."
        reviewed: 2026-12-14
      - vendor: codex
        basis: "Maintainer decision 2026-12-10. OpenAI publishes codex-plugin-cc (Claude Code drives local Codex on a ChatGPT sign-in). Terms of Use bar programmatic extraction of Output in general terms."
        reviewed: 2026-12-14
      - vendor: grok
        basis: "Vendor docs: headless mode 'to automate tasks, script workflows' with cached login (xai-org/grok-build user guide 14). AUP bars only 'unauthorized' automated access."
        reviewed: 2026-12-14
      - vendor: antigravity
        modes: [review, quick]
        basis: "Express permission: 'calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode' (antigravity.google/terms). Not as 'a raw model proxy for an external agent loop'."
        reviewed: 2026-12-14
```

Each entry also accepts `max_parallel` (default 1; see D10) and `modes` (default: all
of the lane's dispatch modes; see D11).

`vendor-status` warns when `reviewed` is older than `review_after_days`. It is a
warning, not a denial: terms going stale should prompt a re-read, not break dispatch
mid-run.

The strength of the basis differs by vendor and the `basis` text says which kind it
is: express permission (`antigravity`), vendor documentation of scripted use (`claude`,
`grok`), or a published vendor integration plus maintainer decision (`codex`).

### D4 — Tier order stays; the gate is a filter in front of tier 1

Reordering tiers globally (SDK before CLI) would also demote `codex`, `grok` and `pi`,
whose CLI lanes are agentic (they read the worktree) while the SDK lanes only see the
review packet. Instead the gate removes a denied CLI lane before tier selection and
records it in `last_exclusions` and the manifest's `excluded_lanes` with reason
`policy_subscription_headless_denied`. The existing fall-through to SDK and
OpenAI-compatible lanes then applies unchanged.

The policy exclusion is not written to the probe cache. It is a configuration fact,
recomputed on every discovery, and must not expire after a TTL.

### D5 — Credential isolation in the subprocess environment

| Lane `auth` | Vendor API-key variables | Declared `api_key_env` |
|---|---|---|
| `subscription` | removed (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `XAI_API_KEY`) | n/a |
| `api_key` | only the declared one passes | required; `can_dispatch` false without it |
| `none` | unchanged | unchanged |

`REVIEW_DISPATCH_ENV_PASSTHROUGH` cannot re-add a removed key name for a
`subscription` lane.

### D6 — Metered lanes for a vendor that is later denied

- **Claude:** `claude-remote`'s `anthropic` SDK lane already exists and would become
  the selected route. An agentic alternative, `claude --print` with `auth: api_key`, is
  added only if task 4.3 shows by observation that the CLI authenticates with the key
  when a stored login is also present. This follows the repository's practice of
  recording CLI behaviour empirically before configuring it.
- **Gemini:** add `antigravity-remote` with an `sdk` block (`google` package;
  `_call_google` already exists) and add `google` to `credential_vendors`.
- **Either, via gateway:** `pi-local` and the OpenAI-compatible lanes can already run
  Claude and Gemini models through OpenRouter under the existing spend ceiling.
  Vendor deduplication counts these as vendor `pi`/`openrouter`, so they add capacity
  but not a distinct vendor for quorum; `openrouter-review-lane` addresses that.

### D7 — Manual handoff with advisory ingestion

`review_dispatcher.py --handoff` and `/quick-task --handoff` write, for each
policy-denied lane, `handoffs/<agent_id>-<mode>.md` containing the prompt, the exact
argv, the findings schema the output must satisfy, and the path to save the output to.
The human runs it in their own terminal.

`review_dispatcher.py --ingest-handoff <result-file> --vendor <agent_id>` reads a saved
result. It is validated against `review-findings.schema.json` like any vendor result;
an invalid file is rejected. Accepted findings are stored with `advisory: true` and
`source: "manual_handoff"` and keep their vendor attribution. They are shown alongside
the round's findings but are excluded from quorum, from the reviewer count, and from
consensus agreement counts, so a round cannot be made to pass by producing files.
Ingestion is tied to the round the handoff was written for; a result for a different
round id is rejected.

*Alternative: detect a TTY and allow the denied CLI when a human is present.*
Rejected. The orchestrating agent, not the human, would still be the one spawning the
process, which is the pattern in question.

*Alternative: let an ingested handoff count as a reviewer.* Rejected. The dispatcher
cannot verify what produced the file.

### D8 — Probe auth follows the lane's credential

For an `api_key` CLI lane, L2 is `auth_ok` when the declared variable is set and
`auth_failed` otherwise; the lane's `auth_status_args` are not run, because they
report on the stored subscription login. The variable's value is never read into
output.

### D9 — The gate covers dispatcher-started processes only

The gate filters lanes the dispatcher would start as subprocesses. A subscription CLI
session that a human starts by hand is outside it, however long it runs and whether or
not it claims coordinator work-queue tasks (maintainer decision 2026-12-10). The
dispatcher does not start, restart, or supervise such sessions, and nothing in this
change inspects work-queue claims.

The boundary is who starts the process. If a later change has an agent launch queue
workers on a subscription CLI, that launch is a dispatcher-started process and falls
under the gate.

### D10 — Concurrency cap on subscription lanes

Volume is the limit every vendor names, so each allow entry carries `max_parallel`,
default 1. Before starting a `subscription` CLI process the dispatcher takes one of the
vendor's `max_parallel` slots, implemented as lock files in the per-machine state
directory the probe cache already uses, so the cap holds across concurrent dispatcher
processes and worktrees. The slot is held for the life of the subprocess and released
on exit, timeout or crash (the lock is tied to the holding process).

A dispatch that cannot get a slot waits, bounded by its own timeout budget. If the
budget runs out it fails with reason `subscription_parallel_limit`. That is a local
scheduling outcome, not a vendor fault: it is not written to the probe cache and does
not trip the circuit breaker. `api_key` and `none` lanes are not capped.

*Alternative: cap inside one dispatcher process only.* Rejected. Parallel work packages
and worktrees each run their own dispatcher, which is exactly the fan-out to bound.

*Alternative: a token or request-rate budget.* Deferred. It needs vendor quota data
that the usage ledger (`add-model-usage-ledger`) will supply.

### D11 — Allow entries can be limited to dispatch modes

An entry's optional `modes` list names the dispatch modes it covers. A subscription
lane is denied for any mode not listed. `antigravity` is allowed for `review` and
`quick` only: its terms permit being called "as a tool or subagent from another
harness" and prohibit acting as "a raw model proxy for an external agent loop", and the
`alternative` (implementer) mode inside an iterate loop is the use closest to that
boundary. The exclusion reason for a mode outside the list is the same
`policy_subscription_headless_denied`, with the mode recorded.

## Sequence

```mermaid
sequenceDiagram
    participant S as Skill (review / quick-task)
    participant D as discover_reviewers
    participant P as policy (agents.yaml)
    participant L as per-vendor slot (machine-wide)
    participant C as CLI lane
    participant K as SDK / OpenAI-compatible lane
    S->>D: discover(mode)
    D->>P: lane.auth, allow entry (modes, max_parallel)
    alt auth=subscription and (vendor not allowed or mode not in entry.modes)
        D-->>S: excluded_lanes += policy_subscription_headless_denied
        D->>K: can_dispatch(mode)?
        K-->>D: yes (API key resolved) / no → skip vendor
    else allowed
        D-->>S: reviewer (cli)
        S->>L: acquire slot (wait within timeout budget)
        L-->>S: slot / subscription_parallel_limit
        S->>C: run with isolated env (D5), release slot on exit
    end
    opt --handoff
        S->>S: write handoffs/<agent>-<mode>.md for denied lanes
    end
```

## Risks

| Risk | Mitigation |
|---|---|
| A vendor's terms change or enforcement tightens | `reviewed` date and staleness warning (D3); removal is a one-line edit; metered lane and handoff remain |
| A cap of 1 slows parallel work packages | `max_parallel` is per vendor and editable; waits are bounded by the dispatch timeout |
| A crashed dispatcher leaves a slot held | Slots are process-tied locks released by the OS on exit |
| Quorum drops if a vendor is later denied and has no key | `--check-vendors` already fails below quorum; the exclusion reason names the fix |
| `claude -p` defaults to `--bare` in a future release and stops using the subscription login | Task 4.3 records current behaviour; the probe's L1 flag check catches a changed CLI |
| Collision with `openrouter-review-lane` in `discover_reviewers` | Land sequentially; the gate is a self-contained pre-filter |

## Migration

1. Add `auth` to all eight `cli` blocks and the policy block with the D3 allow list.
2. Land the gate, credential isolation and concurrency cap. The only behaviour change
   on the maintainer's workstation is that `antigravity-local` no longer dispatches in
   `alternative` mode and each subscription vendor runs one process at a time.
3. Re-run `install.sh` so runtime skill copies in consumer repositories pick up the
   new dispatcher.

## Resolved Questions

Decided by the maintainer on 2026-12-10:

1. Manually started long-running subscription CLI jobs stay outside the gate (D9).
2. `codex` stays on the allow list for now (D3).
3. A completed manual handoff is ingestible as advisory, non-quorum findings (D7).

Decided by the maintainer on 2026-12-14, after the terms review:

4. All four vendors are allowed, each with its quoted basis (D3).
5. Subscription lanes are capped at `max_parallel`, default 1 (D10).
6. `antigravity` is allowed for `review` and `quick` modes only (D11).
