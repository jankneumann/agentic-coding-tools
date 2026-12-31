# What Infinitary adds beyond firstmate, and where it challenges this design

**Status**: Assessment (2026-12-21). No code changed by this document.
**Source**: `infinitary-labs/infinitary-apps` at `a46cd095e7f4` (MIT), by Kun Chen, the successor
of `kunchenguid/firstmate`.
**Scope**: which Infinitary capabilities fit the agent-coordinator and skills design as it stands,
which raise a design question worth a deliberate evaluation, and which should be declined.
**Basis**: about 40 of Infinitary's 141 documentation pages (`STRATEGY.md`, `AGENTS.md`,
`docs/principles.md`, `primitives/`, and the orchestration and delivery pages listed under
[Sources](#sources)). Its source code was not read, so every statement about Infinitary below is
what its documentation says, not verified behaviour.

## Summary

Infinitary is mostly a harder-edged version of ideas this repository already imported. Fourteen
capabilities fit existing roadmaps and need no new design (group A). Three are real paradigm
questions (group B). Four should be declined, because they follow from Infinitary being a
single-owner desktop product, which this repository is not (group C).

| Group | Count | What it means |
|---|---|---|
| **A. Fits the current design** | 14 | Lands in an existing roadmap, spec or change as an extension. |
| **B. Paradigm question** | 3 | Contradicts a current direction; needs an evaluation with a decision rule set in advance. |
| **C. Decline** | 4 | Correct for Infinitary, wrong here; the reason is recorded. |

The three paradigm questions, in the order they should be answered:

1. **Reach, not verdicts.** Should code hold only typed facts, effect consent and physical limits,
   with every other judgment moved to agent instructions and measured by replay?
2. **Workflow as tasks plus guidance.** Should a guided way of working be parent and child tasks
   on the work queue plus one guidance document, instead of a feature-named runner?
3. **One gate on every tool call.** Should dispatched workers pass a single coordinator decision
   at the tool-call boundary on every vendor, instead of the coordinator advising harnesses?

The first is the cheapest to adopt and the one the other two depend on, because it supplies the
test for what a runner or a gate is allowed to decide. None of the three can be judged without a
replay gate (A4), so that item comes first in the sequence.

## What Infinitary is, in the terms this repo uses

Infinitary is an Electron desktop app with phone companions. It **is** the harness: it launches
model sessions through Pi (in process), the Claude Code client and Antigravity, and holds one
policy over all of them. One orchestrator serves one human. Work returns as decision cards rather
than as a transcript.

| Infinitary term | Meaning | Nearest thing here |
|---|---|---|
| Captain | The one human the app serves | The operator, or a principal in team mode |
| First mate | The orchestrator, one per captain | The `supervise` role |
| Crewmate | A worker on one task in its own working copy | A dispatched phase agent in a managed worktree |
| Card | A decision to make or a result to see; exists only when work cannot move without the captain | An approval-gate decision; no direct equivalent as a surface |
| Task record | The durable row for a piece of work, with the captain's words verbatim and every consent | OpenSpec change directory, session log, evidence ledger, work-queue row |
| Task graph | Parent (containment), `blocks` (ordering), basis and typed result (hand-off) | Work queue `depends_on`, work packages, handoffs |
| Sequence | A guided way of working, written as guidance, run by no engine | A workflow skill (`plan-feature`, `autopilot`) |
| Program | A deterministic script a worker writes; the host runs it and files each part as a child task | Autopilot's phase machine; the planned effects journal |
| Care (Quick, Default, Careful) | How much proof a change owes, derived from the captain's words and repo config | No separate concept; partly folded into execution tier |
| Hold | A place the host stops work, with a level and a way past | A trust-posture gate; an enforcement-registry rule |
| Decision question | One typed, bounded model read with a closed answer | The `system_one` helper |
| Standing direction | An ongoing instruction delivered whole to every conversation it applies to | `AGENTS.md`, principles, trust posture |

Its build principles (`docs/principles.md`) are the part with the most consequence for this
repository. The two that matter below:

- **"Build the agent's reach, never its verdicts."** The host hard-codes only typed facts it
  holds, consent for an effect, and physical limits. Code that compensates for a model's judgment
  is "a ceiling". When a rule breaks on a case, the fix generalizes the primitive or the goal; it
  never adds the case. Instructions are "measured by replay, never enforced by a word list".
- **"Reuse the primitives you already have."** A guided way of working is a parent task with child
  tasks, not its own runner, and "the host never learns the feature's name".

## Already absorbed

These came from Kun Chen's earlier work and are in the repository. They are listed so that nothing
below re-proposes them.

| Idea | Where it lives here |
|---|---|
| The orchestrator as a promoted role (firstmate) | `supervise` skill, `docs/proposals/supervisor-orchestration.md` |
| Typed bounded decisions (Jev, System One) | `packages/system-one-decisions`, `docs/proposals/jev-system-one-integration-assessment.md` |
| Agent-native tool output (AXI) | `openspec/changes/axi-align-coordinator-output` |
| HTML artifacts as the feedback surface (lavish) | `docs/proposals/lavish-axi-html-artifact-feedback.md`, `add-visual-plan-review` |
| A vision document as an acceptance policy | `vision` skill |
| Challenge a goal whose premise is untrue | `docs/principles/attack-the-premise.md` |

## Group A: fits the current design

| # | Infinitary capability | Lands in | Change |
|---|---|---|---|
| A1 | A refusal carries what passes | `axi-align-coordinator-output` | Extend the output contract from lists to refusals |
| A2 | Holds registry with level, basis and way past | `docs/enforcement/rules.yaml`, `TRUST_POSTURE.md` | Two new columns |
| A3 | Limits ledger with a shrink-only baseline | `verification-enforcement-discipline` | One new check |
| A4 | Replay gate for prompt and policy changes | `skill-rightsizing` task-replay runner, trajectory scenario harness | Promote replay from benchmark to gate |
| A5 | The card as the approval channel | `approval-gate` spec, operator status surface | Adopt the card contract as the gate's payload |
| A6 | Every verdict and consent keyed to a pushed version | Merge head-SHA pin, evidence ledger | Generalize the pin |
| A7 | Completed-operation repetition wake | `collect-transcripts`, mental-models gap G1 | A live signal to the supervisor |
| A8 | Review handoffs serve deltas | `review-convergence-safety`, convergence rescoping item | Whole assignment once, then changes only |
| A9 | Care separate from execution tier | Tier selection, mental-models gap G7 | A second, independent axis |
| A10 | A new test is seen to fail before it counts | `test-behaviour-not-wiring`, mutation-score guardrail | Instruction text plus report field |
| A11 | A stored finding is evidence, never an instruction | `closed-loop-learning` lesson recall | A rule on how recalled lessons are framed |
| A12 | Repo-declared policy applies only as approved | `trust-posture` spec | Evaluate reading posture from the default branch |
| A13 | Programs with a journaled, replayable run | `durable-execution` effects journal and checkpoints | Borrow the replay and send-once rules |
| A14 | Secrets used only by an exact approved operation | `principal-credential-architecture` | Already the direction; no change |

### A1. A refusal carries what passes

Infinitary's rule: every fault is named by the tool's own parameter names, with what came, what
passes with an example, and the allowed values, so that one corrected call then passes. One
translator words every schema refusal.

`axi-align-coordinator-output` already gives list responses a definitive `count`, a `truncated`
flag and `next_steps`. Refusals are the other half of the same contract and are where an agent
burns the most turns. Apply the same envelope to guardrail blocks, lock conflicts, policy denials
and work-queue claim failures: the field that failed, the value received, an example that passes.

### A2. Holds registry columns

Every Infinitary hold is one row with a level (`fixed` or `soft`), what it rests on (a record the
app holds, consent, an outside fact, a physical limit, or a made-up number), what it holds, and
what passes it. A check keeps the list, the code sites that cite it and the documentation table in
step. Which level a hold takes is a judgment its author and reviewer make, "never a lint".

The enforcement registry here already records a rule's level, enforcer and proving commit.
`TRUST_POSTURE.md` already records a disposition per gate. Neither records **why the rule exists**
or **what legitimately passes it**. Adding `rests_on` and `passes_by` to both gives the vocabulary
that paradigm question B1 needs, and costs two columns.

### A3. Limits ledger

A script lists every named constant in host code whose name contains a limit word (`MAX`, `CAP`,
`BUDGET` and so on). Each is in one of two lists: limits that rest on a fact, consent or a
physical bound, and a `BASELINE` of numbers the app made up. The check fails on a limit in neither
list. The baseline only shrinks; a new made-up number is a change its pull request must explain.

This is a small enforcer that fits the registry as it stands. Candidates it would surface here
include round caps in `convergence_loop.py`, thresholds in `complexity_gate.py` and budgets in
`token_budget_check.py` (not classified by this document; see B1).

### A4. Replay gate

Infinitary replays recorded sessions against the current host code and prompts. Only the models
are recorded; the orchestration logic runs for real. A metric that moves in its bad direction
fails the gate, and the baseline changes only in a pull request that says, per moved number, why.
No prompt, lint or routing change ships without it.

`skill-rightsizing` plans an archived-change task-replay runner and a sealed holdout, and the
trajectory scenario harness is complete. The gap is the **gate**: today a `SKILL.md` edit or an
archetype prompt change merges on review alone. Promote replay to a required check for changes
that touch skill prose, archetype prompts, routing or gate logic. This is the prerequisite for
every evaluation in group B.

### A5. The card as the approval channel

`TRUST_POSTURE.md` records that `notify_with_timeout` cannot proceed because no
approval-notification channel exists, so `pr_creation` was set to `auto` as a workaround.
Infinitary's card contract is a design for that channel:

- A card exists only when work cannot move without a decision or a fact. Progress goes elsewhere.
- Choices arrive unpicked, with one marked recommendation and what each costs.
- A result card carries its evidence: what changed, before and after, which checks ran. A claim
  that was not checked says so, and a failed read never shows as empty or passing.
- A yes is a grant that names one action. It is kept and served to the same work, so the human is
  asked once. Evidence is not consent.

Adopt the **contract**, not the desktop UI: make it the payload schema of the approval gate's
interviewer abstraction, and let the surface be whatever is available (a PR comment, an issue, the
kanban visualization, a notification). This also serves the "make human gates non-blocking"
candidate and the operator status surface.

### A6. Facts keyed to a version

Infinitary's change record gives each pushed version its own row holding the checks read, the
review verdict, the published story and the consent given **at that version**. The merge
head-SHA pin here is one instance of the same idea. Generalize it: a review verdict, a validation
result and an approval each name the commit they cover, and each is void on a later head unless
explicitly carried forward.

### A7. Repetition wake

Infinitary counts exact completed tool operations. Three identical failures, or ten identical
successes, send one wake to the orchestrator, which judges whether the repetition is legitimate
(prescribed reruns and polling are). There is no automatic interruption and no spending cap.

`collect-transcripts` finds struggle signals after the fact. This is the live form and addresses
mental-models gap G1 (swarming versus retry). The host counts; the supervisor judges.

### A8. Review handoffs

A reviewer conversation reads its whole assignment once. Each later round carries only what
changed, plus the history of findings the builder declined, so declined findings converge rather
than recur. A restarted reviewer reads the newest builder report, not all of them. This fits the
"rescope review convergence to disagreement routing" item directly.

### A9. Care separate from tier

Infinitary derives care from the user's words and the repository's configured value alone, "never
the intelligence tier or an escalation". The host stores the name as a typed fact and selects
guidance by it; it enforces nothing by it.

Here the execution tier (coordinated, local-parallel, sequential) is chosen from coordinator
availability and feature complexity, and how much proof a change owes travels with it. These are
two questions. Separating "how careful" from "how parallel" addresses gap G7.

### A10. A new test is seen to fail

Before offering a merge, the worker runs each test its change adds once against code the test
should reject, sees it fail, restores the code and reports the break and the failure. The rule
names the three tests that cannot fail: one whose expected value the code under test computes, one
that asserts what a stand-in was set to return, and one with no assertion. This is
`test-behaviour-not-wiring` made checkable per change, cheaper than a mutation-score run.

### A11. Recalled findings are evidence

"Tasks own work, instructions and approvals own authority, and knowledge owns reusable claims: a
finding is evidence to weigh, never an instruction or a permission." `closed-loop-learning` plans
to inject recalled lessons into prompts. State this rule before that ships: a recalled lesson is
framed as evidence with its source, never as a directive, and never widens what an agent may do.

### A12. Policy applies only as approved

Infinitary reads a repository's `.infinitary` folder "as committed on the repository's default
branch". A file can declare a rule but never turn it on or widen what it may do.

`load_posture` in `skills/shared/trust_posture.py` reads `<repo_root>/TRUST_POSTURE.md` from the
working tree. In a managed worktree that is the branch's copy. Whether a branch edit to the
posture is caught before it takes effect (a `posture_digest` exists) was not traced for this
document. Worth an explicit answer: either the posture is read from the default branch, or a
posture change on a working branch is itself a blocking gate.

### A13. Programs and the effects journal

An Infinitary program is plain JavaScript a worker writes. The host runs it in a realm with no
files, network, timers, clock or randomness, files each `task()` call as a child task, and records
each call's digest on the task record. After a crash the script replays from the top and a call
whose digest matches a recorded one takes the recorded answer. A write is sent once.

`durable-execution` plans an effects journal with replay policies and phase checkpoints. The idea
is the same; borrow the digest-matched replay and the deterministic realm. Whether workers should
author such scripts at all is paradigm question B2.

### A14. Secrets

"An agent never sees a secret's value"; custody plus exact approved program or operation use. This
is already the direction of `principal-credential-architecture`.

## Group B: paradigm questions

### B1. Reach, not verdicts

**What Infinitary does.** Every new hold, cap, constant or served sentence answers which of four
kinds it is: a typed fact the host holds, consent for an effect, a physical limit, or otherwise a
verdict that goes to the agent. A compensation for today's model is kept only if marked as a
ceiling. Three nets keep the principle: typed checks on every push (holds registry, limits
ledger), measured checks on relevant changes (replay gate, override counts), and a weekly audit
an agent runs. "The host only counts; the agent audits."

**Where it conflicts.** The completed item "encode autopilot gates and goal gate in code" and the
growing enforcement registry move the other way. There is also an internal tension already:
`verification-enforcement-discipline` adds enforcers while `skill-rightsizing` cuts rules, and
nothing says which a given rule should be.

**What survives the test.** The proven enforcers here are typed facts and pass it unchanged:

- The merge verdict pinned to a head SHA is a fact about a version.
- A vacuous worker result is a fact about a payload.
- A literal OpenSpec change path in a test is a fact about source text.
- A `block` disposition on `merge` is effect consent.

**What it puts in question.** Phase-order rules, convergence round caps, complexity thresholds and
token budgets are candidates for "a number the app made up". This document does not classify
them; that is the evaluation.

**The counterexample worth keeping in mind.** Infinitary also moved judgment **into** code where
the question was closed: supervision used to be a model session and is now a typed "whose turn"
rule. The principle is not "prefer prompts". It is that closed facts belong in code and open
judgments belong with the agent, and that each side should be honest about which it is.

**Evaluation.**

1. Land A2 and A3, so the vocabulary exists.
2. Classify every enforcement-registry row and every gate in `skills/autopilot/scripts/` by what
   it rests on. Author and reviewer make the call; no lint does.
3. Rows that rest on a made-up number go on a baseline that may only shrink.
4. For each baseline row, write the guidance that would replace it and run A4's replay on both.

**Decision rule.** Set before step 4, in the same way `skill-rightsizing` pre-registers its
holdout rule: a baseline row is removed when the guidance-only arm does not regress the replay
metrics, and kept and marked as a ceiling when it does.

**Recommendation.** Adopt as a classification discipline. It is cheap, it resolves the
add-enforcers versus cut-rules tension, and it does not require removing anything on faith.

### B2. Workflow as tasks plus guidance

**What Infinitary does.** Its feature, bugfix, refactor, ideation and explainer flows are one
guidance document. The orchestrator opens an ask of more than one step as a parent task with each
step a child, starts each step when its turn comes, and bends the plan on the human's words. The
governing rule, in the author's words: "it should look just like a regular parent task with some
child tasks. all the special knowledge about how to handle 'sequences' should exist in natural
language instructions." Nothing in the host advances a sequence. The generic pieces it runs on are
a basis (the task a step builds on), a typed `result_schema`, `branch_from` and `merge_from`, and
`blocks` links. Where the next step follows mechanically, a worker writes a program (A13).

**Where it conflicts.** This repository has 78 skills, and `autopilot` is a phase machine with
`loop-state.json` as its source of truth (`docs/guides/work-queue-truth-projection.md`). Each
workflow is a named runner with its own state.

**Why it might be right here.** The work queue already has `depends_on`. A workflow expressed as
queue rows would give one place to see what is running, one resume path, and one way to bend a
plan mid-flight, which is mental-models gap G4 (mid-implementation plan drift).

**Why it might be wrong here.** Infinitary routes most work to strong models and measures its
guidance by replay. This repository deliberately routes phases to lower tiers through archetypes,
and a lower-tier model may need the procedure a runner encodes. OpenSpec artifacts are also a
contract between phases that a free-form task graph does not obviously replace.

**Evaluation.** A prototype, not a migration:

1. Add a basis and a typed result to work-queue rows (additive; `depends_on` stays).
2. Express one `autopilot` run as a parent row with child rows per phase, with the phase order
   written as guidance to the supervisor rather than as a state machine.
3. Use `skill-audit`'s layer classification (contract, constraint, procedure, teaching) to decide
   which skill sections become guidance and which remain contracts.
4. Compare both arms on A4's replay, per dispatch tier.

**Decision rule.** Set per tier before the run. A plausible outcome is a split: guidance for
frontier-tier phases, runners retained where a lower tier regresses.

**Recommendation.** Evaluate; do not adopt on the argument alone. This is the largest shift on
the list and the one most sensitive to the multi-vendor, multi-tier design.

### B3. One gate on every tool call

**What Infinitary does.** Every tool call a worker makes passes one gate on every model. The order
is fixed: an administrator's typed rule, then hooks, then a free pass for reads, edits inside the
working copy and the app's own tools, then the approval mode (full access, automatic review by a
reviewer model, or ask first). A call the gate cannot decide does not run. Per runtime it attaches
through a `PreToolUse` hook (Claude Code), `beforeToolCall` (Pi), or a forced permission request
(Antigravity). Policy sources merge strictest-wins, and an unreadable source counts as turning
everything off.

**Where it conflicts.** The host-assisted invariant here means the coordinator advises harnesses
it does not own. Guardrails are a check an agent chooses to call. The one enforced hook found is
`irreversible_guard.py` on `Bash` in `.claude/settings.json`, which covers Claude Code only.

**A middle path.** Infinitary can gate every call because it launches every runtime. The
dispatcher here also launches every **dispatched** worker. It owns their launch configuration and
could install a per-vendor pre-tool hook that asks one coordinator decision endpoint, failing
closed when the endpoint is unreachable or the answer does not parse. Interactive host sessions
stay as they are. This belongs in `dispatch-governance`, beside "enforce isolation at dispatch
with an OS-level sandbox".

**Evaluation.**

1. For each authorized vendor harness, establish whether a pre-tool hook exists and whether it
   can block (Claude Code: yes; the others need checking against current documentation).
2. Define the decision order once, as a pure function over typed facts, with an exhaustive test
   over its inputs.
3. Pilot on one vendor in shadow mode: record what the gate would have decided, block nothing.
4. Measure the false-block rate and added latency per call before enforcing.

**Recommendation.** Evaluate the middle path. Do not adopt "be the harness": it would abandon
vendor neutrality, which is the point of this repository.

## Group C: decline

| # | Infinitary choice | Why it is right there | Why not here |
|---|---|---|---|
| C1 | One task record at one "home" is the truth | A single-owner app with one database | "Git is truth; the database is a projection" suits ephemeral cloud containers and several principals. Take the record's **contents** only: the user's words verbatim, each consent and what was pressed. |
| C2 | "No diffs to review"; batch merging with no pull request per change | The owner reviews risks, proof and architecture on a card | In a shared repository the pull request is the review surface. Reviewer-shaped PRs can carry the five report headings (intent, what changed, verified, risk, not done) and before/after evidence. |
| C3 | Home-computer topology, work devices, phone companions, panels | It is a product | Not relevant to a coordinator. One pattern transfers: a rule about what every environment keeps is written once, with a closed list of reasons a copy may differ, which would suit the local versus cloud divergence notes. |
| C4 | One orchestrator serves one human, also inside a team | A deliberate product scope | The multiplayer roadmap, the ownership map, locks and Cedar policy are ahead of Infinitary here. It treats worktree isolation as "a social boundary" and has no lock primitive. |

## Sequence

| Step | Items | Why here |
|---|---|---|
| 1 | A1, A2, A3 | Small, independent, and A2 and A3 supply the vocabulary for B1 |
| 2 | A4 | Nothing in group B can be judged without replay |
| 3 | B1 classification | Decides what runners and gates may hold, which B2 and B3 need |
| 4 | A5, A6, A12 | The approval channel and version-keyed consent unblock non-blocking human gates |
| 5 | B2 prototype, B3 shadow pilot | The two expensive evaluations, run against the replay gate |
| Any time | A7, A8, A9, A10, A11 | Independent of the rest |

## Risks and counterarguments

- **Survivorship in the source.** Infinitary's documentation records what its author decided, not
  what failed. Its rules were tuned on one codebase with one human and mostly strong models.
- **Replay is a prerequisite Infinitary already has.** "Measured by replay" carries the whole of
  "reach, not verdicts". Without A4, removing a coded gate is an act of faith.
- **Instructions drift across vendors.** Guidance that one model follows another may not. Every
  group B evaluation has to be run per vendor and per tier, not once.
- **The registry was built from incidents.** Each proven enforcer here has a commit on `main` it
  fails on. That evidence outranks an argument from principle; B1 classifies rules, it does not
  presume any is wrong.
- **Scale of documentation.** Infinitary carries roughly 1.5 million words of documentation.
  Borrowing its ideas should not mean borrowing that volume; its own `AGENTS.md` enforces a
  word budget on itself.

## What was not verified

- Infinitary's source code. Every claim about its behaviour is from its documentation.
- About 100 of its documentation pages, including the forge, devices, helper and testing pages.
- Whether a working-branch edit to `TRUST_POSTURE.md` is caught before it takes effect (A12).
- Which authorized vendor harnesses other than Claude Code expose a blocking pre-tool hook (B3).
- The classification of any specific autopilot gate or constant (B1). The files are named as
  candidates only.

## Sources

Infinitary pages read, relative to its repository root at `a46cd095e7f4`:

- `README.md`, `STRATEGY.md`, `AGENTS.md`, `.architecture.json`
- `docs/README.md`, `docs/principles.md`, `docs/from-firstmate.md`
- `docs/agents-reach.md`, `docs/delivery-rigor.md`, `docs/action-gate.md`,
  `docs/harness-policies.md`, `docs/sequences.md`, `docs/replay-harness.md`
- `docs/tool-repetition.md`, `docs/review-handoffs.md`, `docs/miss-deriver.md`,
  `docs/corpus-export.md`, `docs/supervision-extractor.md`, `docs/project-files.md`,
  `docs/knowledge.md`, `docs/lessons.md`
- `primitives/README.md`, `primitives/tasks.md`, `primitives/programs.md`,
  `primitives/changes.md`, `primitives/decision-questions.md`,
  `primitives/standing-directions.md`
- Section headings only: `docs/routing.md`, `docs/decision-models.md`,
  `docs/orchestrator-contract.md`, `docs/task-graph.md`, `docs/inbox.md`, `docs/report-sort.md`,
  `docs/heavy-runs.md`, `docs/kind-classifier.md`, `docs/firstmate-runaway-hardening.md`

Local artifacts checked: `docs/agent-coordinator.md`, `openspec/project.md`,
`docs/mental-models.md`, `TRUST_POSTURE.md`, `openspec/specs/approval-gate/spec.md`,
`skills/shared/trust_posture.py`, `agent-coordinator/src/work_queue.py`,
`.claude/settings.json`, `docs/guides/work-queue-truth-projection.md`,
`openspec/changes/axi-align-coordinator-output/proposal.md`, and every
`openspec/roadmaps/*/roadmap.yaml`.
