# Change: harden-expedite-report-probing

## Why

`make-expedite-fail-closed-on-missing-validation` (#702) made `/expedite` block when no
validation report exists, and let `--accept-missing-validation "<reason>"` record an
override for a report that is genuinely absent. The rule it depends on is that a report
that is *present but unreadable* fails and is never treated as missing, so the override
cannot mask it. The codex and grok reviews of #702 found that the four places that probe
and read reports do not keep that rule:

1. **A dangling or looping symlink counts as missing.** `Path.exists()` follows links, so
   `_probe_paths` (`expedite.py:117`) and `_report_missing` (`:109`) report a broken link
   as absent. `--accept-missing-validation` then turns it into a pass, and the rework
   check returns `skip`. `gate_logic.check_phase_status` (`:557`) returns `missing` for
   the same link.
2. **A FIFO or a character device hangs the reader.** No site checks for a regular file.
   `read_text()` on a FIFO blocks forever. On `/dev/zero` it never ends. This applies to
   `gate_logic.py:560`, `rework_report.py:169`, and therefore expedite as well.
3. **A permission or decode error escapes `gate_logic`.** `check_phase_status` has no
   `try`, so the CLI prints a traceback, and autopilot's `goal_gate.py:247` propagates the
   exception. Expedite catches it only because of a broad `except Exception` around the
   call.
4. **The same path is checked several times.** `expedite.py` calls `exists()` at `:109`,
   `:117`, `:150` and again at `:238`, then `gate_logic` checks it again and re-opens the
   file once per required phase. Each call can see a different file. This is a TOCTOU:
   the path checked is not guaranteed to be the file that gets read.
5. **The AST guard is narrow.** `test_skill_md_drift.py:245-259` keeps the "missing
   rework report = `skip`" leniency inside `check_rework_report` by matching only a
   literal `status="skip"` keyword. It misses positional arguments, a named constant,
   `**{...}`, attribute or `setattr` assignment, async functions, and module-level code.

## What Changes

- **One safe reader**, `skills/validate-feature/scripts/report_io.py`, opens a report
  once and classifies it as exactly one of:
  - `missing`: nothing exists at the path, not even a link;
  - `unreadable`: something exists but cannot be read as a regular text file. That covers
    a dangling or looping symlink, a directory, a FIFO, a device, permission denied, a
    decode error, or an over-size file. The result carries a reason;
  - `ok`: the text of a regular file. A valid symlink to a regular file is followed.

  The reader opens with `O_NONBLOCK` and checks the open descriptor with `fstat`, so a
  FIFO never blocks. The regular-file check is made on the exact inode that is then read.
- **All four read sites use it:** expedite's validation and rework probes,
  `gate_logic.check_phase_status`, `rework_report.load_rework_report`, and autopilot's
  `goal_gate`.
- **A new `unreadable` phase status in `gate_logic`.** `check_phase_status` returns
  `unreadable` instead of raising or hanging. `pre_merge_gate` reads the report once for
  all required phases. The CLI halts with a reason, not a traceback. Every existing caller
  already blocks on anything other than `pass`, so no caller needs a new branch to stay
  closed.
- **Expedite classifies each probe once.** A candidate path is classified a single time.
  An `unreadable` result is *present*: it fails, and the override does not apply to it.
  The repeated `exists()` calls go away.
- **A wider AST guard and behavioural tests.** The guard catches every way of producing a
  `skip` status. A parametrized behavioural test passes each kind of non-regular file
  (dangling link, looping link, directory, FIFO, `/dev/zero` link, mode-000 file, invalid
  UTF-8) through `expedite()`, `check_phase_status`, `load_rework_report` and the goal
  gate, and asserts that each one fails closed within a time bound.
- **Spec deltas.**
  - expedite: MODIFY "Missing Validation Report Blocks Readiness" and "Recorded Override
    for a Missing Validation Report" to name symlinks and non-regular files, and
    "Documented Status Table Matches the Code" to widen the skip guard.
  - validate-feature (new capability spec): ADD "Report Reads Fail Closed" and
    "Unreadable Phase Status".
  - skill-workflow: ADD "Goal Gate Refuses an Unreadable Report".

## Impact

- **Affected specs:** `expedite` (three requirements modified), `validate-feature` (new
  capability, two requirements added), `skill-workflow` (one requirement added).
- **Affected code:** `skills/validate-feature/scripts/report_io.py` (new),
  `gate_logic.py`, `rework_report.py`, `skills/expedite/scripts/expedite.py`,
  `skills/expedite/SKILL.md` (line-neutral), `skills/autopilot/scripts/goal_gate.py`,
  and their tests.
- **Callers that need no change:** `merge_pr._check_pre_merge_gate`, cleanup-feature
  and validate-feature use only the gate CLI's exit code.
- **Overlap:** `scope-active-agent-guard-to-overlap` edits the `active_agents` call in
  `expedite.py` (see design D9).

## Approaches Considered

### Approach 1: Shared descriptor-based reader (Recommended)

A single `report_io.read_report(path, *, max_bytes)` function:

- opens with `O_RDONLY | O_NONBLOCK`;
- checks the descriptor with `fstat` and requires `S_ISREG`;
- reads with a size cap and decodes as UTF-8.

It uses `lstat` only to tell a dangling link (`ENOENT` on open, but `lstat` succeeds)
apart from a truly missing path. Each caller maps the three-way result to its own
vocabulary.

- **Pros**
  - Closes the TOCTOU properly: the check and the read act on the same descriptor.
  - One implementation, so all four sites behave the same way and the behavioural test
    matrix runs against a single function.
  - The FIFO case can no longer hang, by construction, not by timeout.
- **Cons**
  - A new module that two skills (expedite and autopilot) depend on. Both already put
    `validate-feature/scripts` on `sys.path`.
  - `O_NONBLOCK` and `fstat` are POSIX. The repo's targets are Linux and macOS, so this
    is fine.
- **Effort:** M

### Approach 2: Patch each site with `lstat` plus `is_file`

At each site, replace `exists()` with an `lstat`-based check (missing vs present) and
`is_file()`, then read.

- **Pros:** the smallest diff, with no new module.
- **Cons**
  - Four copies of the same subtle logic.
  - The check still happens before the open, so a path swapped to a FIFO between the
    check and the read still hangs.
- **Effort:** S

### Approach 3: Resolve and read once at the entry point, then pass text down

Expedite and `goal_gate` read the report themselves and pass the content to new
text-based `gate_logic` functions.

- **Pros:** no re-reads anywhere downstream.
- **Cons**
  - It changes `gate_logic`'s public API, which the merge_pr CLI, cleanup-feature, and
    validate-feature depend on by path.
  - It still needs Approach 1's reader at each entry point, so it is a superset with
    more churn.
- **Effort:** L

**Recommendation: Approach 1.** It is the only approach that fixes item 4 rather than
narrowing the window. Its single function is what makes the behavioural matrix cheap to
write and hard to bypass.

## Non-Functional Requirements

| Attribute | Metric | Target | Verified by |
|---|---|---|---|
| Resilience | Wall time to a verdict on a FIFO or `/dev/zero` report | < 2 s; the test fails on a hang via a timeout guard | behavioural matrix test |
| Correctness | Non-regular report kinds that yield `ready=True`, with or without the override | 0 of 7 | behavioural matrix test |
| Compatibility | Existing expedite, gate_logic, rework_report and goal_gate tests | all pass unchanged | the local gate set |

## Assumptions

- The size cap is 8 MiB. A larger regular file is `unreadable`. No real
  `validation-report.md` comes close to that.
- `scope-active-agent-guard-to-overlap` also edits `expedite.py`, but only the
  active-agents call. The two changes do not touch the same lines, so whichever merges
  second rebases without conflict.

## Discovery Answers (2026-12-28)

- Unreadable report in `gate_logic`: a new `unreadable` status.
- Symlinks: followed when they end at a regular file; a dangling or looping link is
  unreadable.
- AST guard: widen it **and** add behavioural tests.
- Scope: include `rework_report.load_rework_report` and autopilot's `goal_gate`.
