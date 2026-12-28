# Design: harden-expedite-report-probing

## Context

Four places read a validation or rework report. Each checks the path and then opens it:

| Site | Check | Read | Failure today |
|---|---|---|---|
| `expedite.py` `_probe_paths` :117, `_report_missing` :109, `check_validation_report` :150, `expedite()` :238 | `exists()`, up to four times | via `gate_logic.pre_merge_gate` | a dangling link is "missing", so the override masks it; a FIFO hangs |
| `gate_logic.check_phase_status` :557 | `exists()` | `read_text()` once per required phase | raises on permission or decode errors; a FIFO hangs; `missing` for a dangling link |
| `rework_report.load_rework_report` :166 | `exists()` | `open` + `json.load` | a FIFO hangs; a dangling link is `FileNotFoundError`, so expedite returns `skip` |
| `goal_gate.check_goal_gate` :221 | `is_file()` | `check_phase_status` per heading, `stat()` for mtime | an exception from `check_phase_status` propagates |

`merge_pr._check_pre_merge_gate` runs the gate CLI with `timeout=10`, so it already fails
closed. It needs no change and gets the clean halt reason for free.

## Goals / Non-Goals

**Goals**

- One reader decides missing, unreadable or ok, and every site above uses it.
- A non-regular file can never block a reader.
- A report is read once per evaluation, and the verdict comes from that text.
- The `skip` leniency stays inside `check_rework_report`, whatever form a future `skip`
  takes.

**Non-Goals**

- Changing the probe order or the probed locations.
- Changing `gate_logic`'s public signatures. `check_phase_status(path, heading)` keeps
  its signature, and only its return vocabulary grows.
- Windows support. `O_NONBLOCK` and `S_ISREG` are POSIX, like the rest of the skills.

## Decisions

### D1: The reader decides on the open descriptor

`report_io.read_report(path, *, max_bytes=8 * 1024 * 1024) -> ReportRead`:

1. `fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | O_CLOEXEC)`. This follows
   symlinks.
   - `FileNotFoundError` → try `os.lstat(path)`. If that succeeds, a link is there whose
     target is gone → **unreadable** ("dangling symbolic link"). If it fails too →
     **missing**.
   - `ELOOP` → **unreadable** ("symbolic link loop").
   - `IsADirectoryError`, `PermissionError`, any other `OSError` → **unreadable** with
     the error class and `strerror`.
2. `st = os.fstat(fd)`. If `not stat.S_ISREG(st.st_mode)`, close and return
   **unreadable** naming the kind (directory, FIFO, socket, character device, block
   device).
3. If `st.st_size > max_bytes` → **unreadable** ("larger than the size cap").
4. Clear `O_NONBLOCK` (harmless on a regular file) and read up to `max_bytes + 1`
   bytes. If more than `max_bytes` arrive (the file grew), → **unreadable**.
5. Decode as UTF-8 strictly. A `UnicodeDecodeError` → **unreadable**.
6. Return **ok** with the text and `st` (so callers can use the mtime without a second
   `stat`).

The descriptor is always closed in a `finally`.

Opening a FIFO with `O_RDONLY | O_NONBLOCK` succeeds at once even with no writer, and
`fstat` then shows it is not regular. `/dev/zero` is a character device and is
rejected the same way before any read. Because the kind check is made on the open
descriptor, a path swapped between a check and the open has no gap to exploit.

*Rejected:* `Path.is_file()` and then open. The check and the open act on different
lookups (proposal Approach 2).

### D2: A small frozen result type

```python
@dataclass(frozen=True)
class ReportRead:
    state: Literal["missing", "unreadable", "ok"]
    path: Path
    text: str | None = None      # set only when ok
    reason: str | None = None    # set only when unreadable
    mtime: float | None = None   # set only when ok
```

`ReportRead.missing(path)`, `.unreadable(path, reason)`, `.ok(path, text, mtime)`
constructors keep each state's fields consistent. The module depends only on the
standard library.

### D3: gate_logic reads once and adds `unreadable`

- New private `_phase_status_from_text(content, heading)`, which holds today's
  status-parsing body unchanged.
- `check_phase_status(path, heading)` becomes: `read_report(path)`; missing →
  `"missing"`; unreadable → `"unreadable"`; ok → `_phase_status_from_text`.
- `pre_merge_gate` calls `read_report` once. If the result is not ok, it fails with a
  reason naming the path and the state, without evaluating any phase. `--force` keeps
  its current meaning for a *missing* report only. An unreadable report is not
  overridable, which matches expedite's rule. Otherwise every required phase is
  evaluated from the one text.
- `soft_gate` and `hard_gate` already treat an unknown status as not passing, so
  `unreadable` needs no new branch there. A unit test pins that.
- `main()` wraps the gate call: any `ReportRead` that is not ok prints
  `HALT: <path>: <reason>` and returns 1. No traceback can escape, because the reader
  does not raise.
- The module docstring's status list (:26) gains `unreadable`.

### D4: rework_report gets a typed unreadable error

`load_rework_report(path)` calls `read_report`. Missing → `FileNotFoundError` (unchanged
contract). Unreadable → `ReworkReportUnreadable(path, reason)`, a subclass of `OSError`
so that existing broad handlers keep catching it. An ok result → `json.loads(text)`.

### D5: Expedite classifies each probe once

- `_probe_paths(candidates) -> ReportRead` returns the first result that is not
  missing, or the last missing result if every candidate is missing. Each candidate is
  read at most once.
- `_report_missing` is removed. `check_validation_report` and `expedite()` branch on the
  one `ReportRead`:
  - missing → the existing fail detail, or the override when a reason is given;
  - unreadable → `fail` with a detail naming the path and reason; no override;
  - ok → `gate_logic.pre_merge_gate` evaluated from the text already read.
- To hand the text to `pre_merge_gate` without changing its public signature, the gate
  gets a keyword-only `_preread: ReportRead | None = None`. When set, it is used
  instead of reading the path. `check_phase_status` keeps its signature. (This is the
  narrow form of proposal Approach 3, applied only where expedite needs it.)
- `find_rework_report` returns a `ReportRead` the same way. `check_rework_report`
  returns `skip` only for a missing result.
- `expedite()` computes `overrides` from the same `ReportRead`, not from a fresh
  `exists()`.

### D6: The goal gate reads before it stats

`check_goal_gate` replaces the `is_file()` check with `read_report(report_path)`:
missing → `REASON_REPORT_MISSING`; unreadable → new
`REASON_REPORT_UNREADABLE = "validation report unreadable"`, with the reader's reason in
`evidence["report_unreadable_reason"]`. `_report_time` keeps its git-based timing, and
its mtime fallback uses `ReportRead.mtime` instead of a second `stat()`, so a link that
dangles after the read cannot raise. Every required section is evaluated with
`gate_logic._phase_status_from_text` on the one text.

### D7: The skip guard walks every way to write `skip`

`test_skip_literal_only_in_check_rework_report` becomes a small visitor,
`skip_status_sites(tree) -> set[str]`. It returns the owning scope (a function name, or
`<module>`, or `<lambda>` within its function) of every node that produces a `skip`
status:

- an `ast.Call` whose keyword `status`, or a `**` mapping literal with a `"status"`
  key, resolves to `"skip"`;
- a positional argument resolving to `"skip"` in a call to `CheckResult`;
- `ast.Assign` or `ast.AnnAssign` to an attribute named `status` with a value that
  resolves to `"skip"`;
- `setattr(x, "status", <skip>)`.

"Resolves to `"skip"`" means a string constant `"skip"`, or a `Name` bound at module
level to that constant. It visits `FunctionDef`, `AsyncFunctionDef`, `Lambda` and
module-level statements. The guard asserts that the owners set is
`{"check_rework_report"}`. A parametrized self-test runs the visitor over seven small
source fixtures (one per indirect form, the spec's
`expedite.skip-guard-catches-indirect-forms`) and asserts each one is caught.

### D8: The behavioural matrix runs every reader against every kind of file

One fixture factory, `make_report(kind, tmp_path)`, builds each of: regular, symlink to
regular, dangling symlink, looping symlink, directory, FIFO (`os.mkfifo`), symlink to
`/dev/zero`, mode-000 file (skipped as root), oversize file, invalid UTF-8. A
`within(seconds)` helper runs the call in a daemon thread and fails the test if it does
not finish in 2 s, so a regression shows as a failure, not a hung CI job. The matrix is
applied to `read_report`, `check_phase_status`, `load_rework_report`, `expedite()` (with
and without the override), and `check_goal_gate`. It lives in
`skills/tests/validate-feature/test_report_reads_fail_closed.py` and imports each skill
by path, so it tests behaviour across skills rather than wiring (principle:
`test-behaviour-not-wiring`).

### D9: Coordination with scope-active-agent-guard-to-overlap

That change's `wp-call-sites` edits only the `active_agents` call in `expedite()`. This
change edits the report probing around it. Whichever lands second rebases. The task
list rebases onto `main` before the final gate run.

## Risks

- **A report that grows while it is read.** It is capped by reading `max_bytes + 1`.
  It cannot hang.
- **Callers that compare a status with `== "missing"`.** A `git grep` for `"missing"`
  in the four sites is part of task 1.1. `cleanup-feature` and `merge_pr` only read the
  CLI's exit code.
