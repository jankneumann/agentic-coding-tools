# Tasks: harden-expedite-report-probing

Test-first throughout. Paths are relative to the repo root.

## 0. Preflight

- [ ] 0.1 Confirm the call sites still match design Context: `git grep -n "exists()\|is_file()"`
  over `skills/expedite/scripts/expedite.py`, `skills/validate-feature/scripts/gate_logic.py`,
  `skills/validate-feature/scripts/rework_report.py` and
  `skills/autopilot/scripts/goal_gate.py`. List every `== "missing"` comparison on a
  phase status across `skills/` and note it in the session log.

  **Dependencies**: None
  **Files**: (none: verification only)

## 1. Shared reader (D1, D2)

- [ ] 1.1 Write `test_report_io.py`. Cover the ten file kinds of D8 (build them with
  the shared `make_report` fixture), each under the 2 s `within` guard:
  - missing only for an absent path;
  - unreadable with a kind-naming reason for a dangling link, a looping link, a
    directory, a FIFO and a `/dev/zero` link;
  - unreadable for mode 000 (skipped as root), oversize, and invalid UTF-8;
  - ok with the target's text and mtime for a regular file and a symlink to one;
  - no case raises.

  **Spec scenarios**: validate-feature.1 (reader-missing-only-when-absent),
  validate-feature.2 (reader-rejects-non-regular), validate-feature.3
  (reader-errors-are-unreadable), validate-feature.4 (reader-follows-good-symlink)
  **Design decisions**: D1, D2, D8
  **Dependencies**: 0.1
  **Files**: skills/validate-feature/scripts/tests/test_report_io.py,
  skills/validate-feature/scripts/tests/report_kinds.py

- [ ] 1.2 Implement `report_io.py`.

  **Dependencies**: 1.1
  **Files**: skills/validate-feature/scripts/report_io.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 2. gate_logic and rework_report (D3, D4)

- [ ] 2.1 Extend the gate tests:
  - `check_phase_status` returns `unreadable` for each unreadable kind, and `missing`
    only for an absent path;
  - `pre_merge_gate` opens the report once for three required phases;
  - `pre_merge_gate` fails on an unreadable report with and without `force`;
  - `soft_gate` and `hard_gate` do not pass `unreadable`;
  - the CLI exits 1 on an unreadable report, names the path and reason, and prints no
    `Traceback`.

  **Spec scenarios**: validate-feature.5 (phase-status-unreadable), validate-feature.6
  (gate-cli-halts-cleanly), validate-feature.7 (gate-reads-once)
  **Design decisions**: D3
  **Dependencies**: 1.2
  **Files**: skills/validate-feature/scripts/tests/test_gate_logic.py

- [ ] 2.2 Implement D3 in `gate_logic.py`, including the private `_preread` keyword on
  `pre_merge_gate` and the docstring status list.

  **Dependencies**: 2.1
  **Files**: skills/validate-feature/scripts/gate_logic.py

- [ ] 2.3 Extend the rework tests: `FileNotFoundError` for an absent path;
  `ReworkReportUnreadable` (an `OSError`) for a dangling link, a directory and a FIFO,
  within 2 s.

  **Spec scenarios**: validate-feature.8 (rework-unreadable-error)
  **Design decisions**: D4
  **Dependencies**: 1.2
  **Files**: skills/validate-feature/scripts/tests/test_rework_report.py

- [ ] 2.4 Implement D4 in `rework_report.py`.

  **Dependencies**: 2.3
  **Files**: skills/validate-feature/scripts/rework_report.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 3. Expedite (D5, D7)

- [ ] 3.1 Extend the expedite tests:
  - a dangling link and a looping link at the first probed path fail, and name the
    path;
  - a FIFO and a `/dev/zero` link fail within 2 s;
  - a symlink to a passing report is READY;
  - the report is opened once, and rewriting it after that open does not change the
    verdict;
  - an unreadable rework report fails instead of skipping;
  - the override does not apply to a dangling link, and `overrides` stays empty;
  - every existing expedite test passes unchanged.

  **Spec scenarios**: expedite.8 (dangling-symlink-fails), expedite.9
  (non-regular-report-fails-fast), expedite.10 (symlink-to-regular-followed),
  expedite.11 (report-read-once), expedite.12 (unreadable-rework-report-fails),
  expedite.21 (override-not-applied-to-dangling-symlink), expedite.3
  (unreadable-report-fails), expedite.18 (override-not-applied-to-unreadable-report)
  **Design decisions**: D5
  **Dependencies**: 2.2, 2.4
  **Files**: skills/expedite/scripts/tests/test_expedite.py

- [ ] 3.2 Implement D5 in `expedite.py`: one `ReportRead` per probe, remove
  `_report_missing`, compute `overrides` from the same result.

  **Dependencies**: 3.1
  **Files**: skills/expedite/scripts/expedite.py

- [ ] 3.3 Replace the skip guard with the D7 visitor. Add the seven-fixture self-test,
  and keep the assertion that the owners are `{"check_rework_report"}`.

  **Spec scenarios**: expedite.23 (skip-guard-catches-indirect-forms), expedite.22
  (skill-table-drift)
  **Design decisions**: D7
  **Dependencies**: 3.2
  **Files**: skills/expedite/scripts/tests/test_skill_md_drift.py

- [ ] 3.4 Update `skills/expedite/SKILL.md:50` to say that a probed path counts as
  found when anything other than nothing is there, and that an unreadable report
  fails. Keep the edit line-neutral.

  **Dependencies**: 3.2
  **Files**: skills/expedite/SKILL.md

- [ ] Checkpoint: run tests, review diff, verify scope

## 4. Goal gate and the cross-skill matrix (D6, D8)

- [ ] 4.1 Extend the goal-gate tests: refused with `REASON_REPORT_UNREADABLE` and the
  reader's reason in evidence for a dangling link, a directory, a FIFO and invalid
  UTF-8, within 2 s and without raising; a symlink to a passing report passes.

  **Spec scenarios**: skill-workflow.1 (goal-gate-unreadable-refuses),
  skill-workflow.2 (goal-gate-good-symlink-passes)
  **Design decisions**: D6
  **Dependencies**: 2.2
  **Files**: skills/tests/autopilot/test_goal_gate.py

- [ ] 4.2 Implement D6 in `goal_gate.py`.

  **Dependencies**: 4.1
  **Files**: skills/autopilot/scripts/goal_gate.py

- [ ] 4.3 Write the cross-skill matrix
  `skills/tests/validate-feature/test_report_reads_fail_closed.py`. It runs every
  unreadable kind through `check_phase_status`, `load_rework_report`, `expedite()` (with
  and without the override) and `check_goal_gate`, and asserts that none yields a pass
  or `ready=True`. Confirm the CI coverage test collects the new directory.

  **Spec scenarios**: expedite.9 (non-regular-report-fails-fast), validate-feature.2
  (reader-rejects-non-regular), skill-workflow.1 (goal-gate-unreadable-refuses)
  **Design decisions**: D8
  **Dependencies**: 3.2, 4.2
  **Files**: skills/tests/validate-feature/test_report_reads_fail_closed.py,
  skills/tests/validate-feature/__init__.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 5. Gates

- [ ] 5.1 Rebase onto `origin/main` (D9), then run the local gate set:
  - `skills/.venv/bin/python -m pytest skills/validate-feature/scripts/tests -q`
  - `skills/.venv/bin/python -m pytest skills/expedite/scripts/tests -q`
  - `skills/.venv/bin/python -m pytest skills/tests/autopilot -q`
  - `skills/.venv/bin/python -m pytest skills/tests/validate-feature skills/tests/ci_coverage -q`
  - `ruff check` on changed files
  - `bash skills/install.sh --check`
  - `openspec validate harden-expedite-report-probing --strict`

  **Dependencies**: 4.3, 3.3, 3.4
  **Files**: (none: verification only)

- [ ] Checkpoint: run tests, review diff, verify scope
