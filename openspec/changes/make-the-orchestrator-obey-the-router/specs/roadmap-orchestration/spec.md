## ADDED Requirements

### Requirement: Executed Routing Decisions

`autopilot-roadmap` SHALL obtain and durably persist a validated routing decision before each synchronous `execute_roadmap` host dispatch when the host supplies a routing resolver. A host that supplies none SHALL retain the prior unrouted path, except that a checkpoint already holding routed attempts SHALL park until a resolver is supplied. The immutable dispatch context SHALL include a decision identifier, selected agent/vendor/model/location, canonical dg-05 isolation, dispatch mode, and ledger work/attempt correlation. The host seam SHALL preserve this context unchanged; the state machine SHALL not call a model SDK or select a vendor locally.

#### Scenario: Ledger-verified vendor switch

WHEN a submitted attempt reports a vendor-limit result
AND active roadmap policy authorizes switching lanes
THEN the orchestrator SHALL resolve a fresh alternate assignment excluding the observed limited lane
AND persist a new attempt before redispatching the same item and phase
AND accept success only when the terminal VendorResultEnvelope/ledger completion matches that attempt's decision identifier and observed lane
AND reject a stale, mismatched, or unavailable completion without treating the phase as complete.

#### Scenario: Routed vendor limit honors wait policy

WHEN a routed attempt reports a vendor-limit result
AND active roadmap policy requires waiting
THEN the orchestrator SHALL close the attempt as vendor-limited and persist `policy_action: wait`
AND SHALL persist the vendor pause and reset window without resolving or dispatching an alternate lane
AND when the phase resumes while policy still requires waiting, SHALL accept only a routing decision for the limited lane.

#### Scenario: Resuming on another lane spends switch budget

WHEN a phase resumes after a vendor-limited attempt that policy paused rather than switched
AND the resolver selects a different lane
THEN the orchestrator SHALL count that change against `max_switch_attempts_per_item`, including after a restart
AND SHALL park without dispatching when the budget is spent or a configured cost ceiling cannot be evaluated.

#### Scenario: Refused switch waits for an operator

WHEN policy authorizes switching but the switch is refused because the budget is spent or a cost ceiling cannot be evaluated
THEN the pause SHALL NOT expire with the vendor's reset window
AND SHALL end only on an explicit acknowledgement
AND once the policy allows the switch, the next routing decision SHALL exclude the limited lane
AND when the operator changes the policy to waiting instead, the phase SHALL resume on the limited lane without spending switch budget
AND a switch that a resume attempts SHALL be refused and recorded the same way when the current policy does not allow it.

#### Scenario: Undispatched switch follows the current policy

WHEN a switch was allowed but the run stopped before dispatching another lane
AND the run resumes
THEN the orchestrator SHALL apply the current policy to that switch and record the result before routing
AND when the policy is now to wait, the phase SHALL resume on the limited lane without spending switch budget
AND when the switch is no longer allowed, the run SHALL park as for any refused switch.

#### Scenario: Reconciled failure keeps its replan request

WHEN the ledger shows that an attempt interrupted by a crash had failed and asked for a replan
THEN the orchestrator SHALL fail the item with that replan request, as it would have without the crash.

#### Scenario: Durable routing text is sanitized

WHEN a host result or resolver supplies free text that contains a credential pattern
THEN the checkpoint SHALL store that text redacted in the ledger, the pause, the escalation and the item failure.

#### Scenario: Router unavailable

WHEN no validated routing decision can be obtained from the configured resolver
THEN the orchestrator SHALL use only a declared static fallback assignment with canonical isolation
OR SHALL checkpoint a fail-closed escalation
AND SHALL NOT dispatch with an un-routed context.

### Requirement: Roadmap Loop Safety Caps

The roadmap execution loop SHALL enforce durable global iteration and no-progress safeguards. Their counters and last durable-progress fingerprint SHALL be checkpointed before each dispatch and survive a resumed process.

#### Scenario: Stuck dispatch trips the cap

WHEN the configured iteration cap is reached or consecutive iterations produce no durable item, phase, or correlated-ledger transition
THEN the loop SHALL checkpoint an explicit parked/escalated outcome and return it without continuing to dispatch.

#### Scenario: Resume does not duplicate a submitted attempt

WHEN a process stops after persisting a prepared attempt and before terminal completion
THEN a resumed process SHALL reconcile the correlated ledger state before any new submission
AND SHALL NOT issue a duplicate dispatch for that attempt.
