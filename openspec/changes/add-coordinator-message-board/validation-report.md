# Validation Report: add-coordinator-message-board

**Date**: 2026-12-19 17:13:38 UTC
**Commit**: 56190e8f453dfa123265a8fcbd328227c5f2fb2d
**Validated tree**: 680e757cfdfd0ef2e6e38ddd60b38f1693af60a3
**Branch**: claude/relaxed-bohr-9pwp2g

Scope of this run: `--phase spec,evidence` in a cloud container with no container runtime.
The working tree had uncommitted edits to three documentation files (`change-context.md`,
`session-log.md`, `docs/decisions/agent-coordinator.md`) and no uncommitted source change, so
every test below ran the code of the commit named above.

## Phase Results

○ Deploy: Skipped (no docker or podman in this container)
○ Smoke: Skipped (no container runtime; see Smoke Tests)
○ Gen-Eval: Skipped (phase not requested)
○ Security: Skipped (phase not requested; deferred to the merge-time gate)
○ E2E: Skipped (phase not requested; deferred to the merge-time gate)
○ Architecture: Not run here (see the flow validation line under "Reported by implementation gate runners")
✓ Task drift gate: 0 unchecked tasks in tasks.md
✓ Traceability: gate passed, exit 0 (78 operations cite 45 requirements)
  - Reported, not failed: `openspec/contracts/agent-coordinator/openapi/messages.yaml`, `status.yaml` and `discovery.yaml` declare no traceability block, so the gate does not check the new operations against the new requirements.
  - Run from the repository root instead of `packages/gen-eval/`; the script does not depend on the working directory.
✓ Spec Compliance: 27/27 requirements verified at `36ea99b` (coordinator-kanban-viz.2 failed at `56190e8`; see Re-verification)
○ Evidence completeness: Not available. The change has no `artifacts/` directory and no `work-queue-result.json` file, so there was nothing to validate and no cross-package overlap check. This is a skip, not a pass.
○ Log Analysis: Skipped (phase not requested)
○ CI/CD: Skipped (phase not requested; no pull request exists)
○ Choices: no ledger

Re-run in this validation at commit 56190e8:

- Coordinator unit tests named in the matrix (18 files): 372 passed, 0 skipped, 0 failed.
- Postgres integration and end-to-end tests with `REQUIRE_POSTGRES_TESTS=1` (`test_session_board_postgres.py`, `test_message_board_postgres.py`, `e2e/test_message_board_e2e.py`): 29 passed, 0 skipped.
- Skills tests named in the matrix (5 files): 120 passed, 0 skipped.
- Kanban `npm --prefix apps/kanban-viz run test:run`: 257 passed, 6 skipped. The 6 skipped tests need a live coordinator and predate this change; none covers the Agents view.
- Live checks against a locally started API and the test Postgres: 35 of 35 passed with the feature flag on and off; 2 of 2 configuration checks passed; 1 follow-up check found the failure recorded below.

Reported by implementation gate runners, not re-run here:

- mypy: clean (95 files).
- ruff: clean.
- `openspec validate --strict`: valid.
- Coordinator unit suite: 3396 passed, 11 skipped.
- Postgres integration and end-to-end suite: 138 passed, 32 skipped (29 need Supabase, 3 row-level-security tests need a live database).
- Kanban typecheck: clean.
- Flow validation: exit 0 with 0 errors and 1120 warnings, but the architecture graph has no nodes for the new modules, so they were not analysed.

## Spec Compliance

**Status**: pass

At `56190e8`, 26 of 27 requirements passed and 1 failed (coordinator-kanban-viz.2). That row was
fixed and checked again at `36ea99b` (see Re-verification), so 27 of 27 now pass. No row is deferred. Per-row evidence is in the
Evidence column of `change-context.md`.

| Req ID | Result | How it was checked |
|--------|--------|--------------------|
| agent-coordinator.1 | pass | Postgres tests; live register: handle assigned, kept on re-registration, requested handle honoured |
| agent-coordinator.2 | pass | Unit tests; live status report stored and shown on the board |
| agent-coordinator.3 | pass | Skills tests |
| agent-coordinator.4 | pass | Unit and Postgres tests; live `GET /status/agents` 401 without a key, 200 with grouped projects |
| agent-coordinator.5 | pass | Skills tests |
| agent-coordinator.6 | pass | Skills tests |
| agent-coordinator.7 | pass | Unit tests; live calls to every messaging route; command line run |
| agent-coordinator.8 | pass | Unit tests with stubbed channels; no real Telegram or mail server was contacted |
| agent-coordinator.9 | pass | Postgres and unit tests; live registration |
| agent-coordinator.10 | pass | Skills and unit tests |
| agent-identity.1 | pass | Unit tests; live: valid key posts as the person, unknown key 403 and nothing stored, board key alone 401, no effect on `/profiles/me` or `/audit`; generated agent environments hold no board key |
| agent-identity.2 | pass | Unit and Postgres tests |
| coordination-bridge.1 | pass | Skills tests |
| coordinator-kanban-viz.1 | pass | Kanban tests |
| coordinator-kanban-viz.2 | pass (failed at 56190e8, fixed at 36ea99b) | Kanban tests (259 passed); live coordinator: thread read with board key 200, held read 403 without and 200 with the key |
| coordinator-kanban-viz.3 | pass | Kanban tests, including the bundle check |
| coordinator-messaging.1 | pass | Unit and Postgres tests; live duplicate request id returns the stored message |
| coordinator-messaging.2 | pass | Unit tests; live 422 `unknown_recipient` with suggestions, 422 `no_recipient` |
| coordinator-messaging.3 | pass | Unit tests; live `instruction` for the person, `note` for an agent, client-supplied kind ignored |
| coordinator-messaging.4 | pass | Unit tests; live inbox read marks nothing, receipt moves the delivery to `delivered` |
| coordinator-messaging.5 | pass | Unit tests; live release without a board key 403 |
| coordinator-messaging.6 | pass | Unit tests |
| coordinator-messaging.7 | pass | Unit and Postgres tests; live audit rows for the post and the delivery, without the body |
| coordinator-messaging.8 | pass | Unit tests |
| coordinator-messaging.9 | pass | Unit tests; live with the flag unset: all seven messaging routes answer 404 `messaging_disabled`, nothing stored, status routes still 200 |
| coordinator-messaging.10 | pass | Unit tests; live thread read shows delivery state, unknown thread 404 |
| multiplayer-collaboration.1 | pass | Skills tests |

### Findings

1. **HIGH, fixed in `64adb54`: the kanban thread panel could not load from the real coordinator (coordinator-kanban-viz.2).**
   `apps/kanban-viz/src/components/ThreadView.tsx` reads `GET /messages?session_id=…` and
   `GET /messages/held` together, with the API key only, and shows "The thread could not be
   refreshed." if either fails. `agent-coordinator/src/messaging_api.py` answers 403 to
   `GET /messages/held` without a board key, and 403 to a session read when the API key's
   identity does not own that session. Measured against a locally started API:

   | Request, API key only | UI key has the session owner's identity | UI key has another identity |
   |---|---|---|
   | `GET /status/agents` | 200 | 200 |
   | `GET /messages?session_id=…` | 200 | 403 |
   | `GET /messages/held` | 403 | 403 |

   Both reads answer 200 once `X-Board-Key` is added. So a sent message never appears in its
   thread, delivery states never update, and held messages are never listed with a release
   action. Posting itself works. The kanban tests pass because they stub `/messages/held` with
   a 200 answer. The two sides each follow their own spec: coordinator-kanban-viz.3 says a
   thread read SHALL NOT carry `X-Board-Key`, while the coordinator requires it. Resolving this
   needs a decision on which side changes, then a test that pins the agreed contract.
2. **LOW: test gap.** No unit test asserts that `coordination-cli msg send` names the key file
   when it is missing. Checked by running the command: exit 1, one line naming
   `~/.config/coordination-cli/board-key`, no request sent.
3. **LOW: test gap.** The agent-identity.1 scenarios "Board key on another route grants nothing"
   and "Agent environment carries no board key" have no dedicated unit test. Both held in the
   live and configuration checks above.
4. **LOW: matrix pointer.** The agent-identity.2 scenario "generated handle skips a configured
   name" is tested in `test_session_board_postgres.py`, not in the `test_discovery.py` the
   matrix names. The test ran and passed.
5. **LOW: traceability.** The three new OpenAPI documents declare no traceability block (see
   the Traceability line above).

## Re-verification

Finding 1 was fixed and a second fault was found while checking the fix. Both were checked at
commit `36ea99b`.

- **Finding 1, fixed in `64adb54`.** The thread panel sends `X-Board-Key` on thread and held
  reads. With no stored key it sends one read without the key, only to learn whether messaging
  is turned off, and does not poll. The kanban spec delta now says the key travels on requests
  that post, release or read board messages. One kanban test was replaced by three and two
  assertions were changed to match.
- **Second fault, fixed in `36ea99b`.** `GET /messages?session_id=<uuid>` answered 500 on
  Postgres: the database layer bound any UUID-shaped filter value as a UUID object, and
  `agent_sessions.id`, `recipient_id` and `sender_id` are TEXT. Claude Code session ids are
  UUIDs, so thread, inbox and receipt queries failed for those sessions. The earlier Postgres
  runs passed because their session ids were not UUID-shaped. `_coerce_filter_value` now leaves
  such values as strings; its unit test, which asserted a UUID object, was changed. The
  end-to-end test now runs with a plain and with a UUID session id.
- **Checks at `36ea99b`.** Coordinator unit suite 3396 passed, 11 skipped. Postgres-backed
  integration and end-to-end suites 139 passed, 32 skipped (29 need Supabase, 3 need row-level
  security on a live database). Kanban suite 259 passed, 6 skipped; typecheck clean. mypy and
  ruff clean. `openspec validate --strict` valid.
- **Live coordinator at `36ea99b`** (local process, Postgres, messaging on, UUID session id):
  thread read with board key 200; unknown session 404; thread read with the API key only, by a
  caller that does not own the session, 403; held read 403 without the key, 200 with it, 403
  with a wrong key.
- **Still open.** A filter value made only of digits, or `true`/`false`, is still coerced by
  shape when compared with a TEXT column. Binding by the statement's parameter types would
  close that; it is a follow-up.

## Smoke Tests

**Status**: skipped

WARNING: no container runtime (docker or podman) is available in this environment, so the
deploy and smoke phases could not run. This change has a deployable surface, so the phase is
skipped, not "not applicable", and it still has to run before merge.

Partial compensation: `agent-coordinator/tests/e2e/test_message_board_e2e.py` starts the real
API process against the local Postgres and passed here, and the live checks in this run started
the API the same way. Neither exercises the production image.

## Security

**Status**: skipped

Phase not requested in this run. Deferred to the merge-time gate.

## E2E Tests

**Status**: skipped

Phase not requested in this run. Deferred to the merge-time gate.

## Result

**Spec compliance passes at `36ea99b`; validation as a whole is incomplete.** The one failing
requirement at `56190e8` is fixed and checked again. Deploy, smoke, security and E2E did not
run in this container (no container runtime), so they remain for the merge-time gate.
Work-package evidence was not available to check (no work-queue result artifacts), and no
choices ledger exists.
