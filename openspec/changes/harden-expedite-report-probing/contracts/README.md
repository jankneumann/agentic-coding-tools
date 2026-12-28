# Contracts: harden-expedite-report-probing

No new contract sub-types apply to this change:

- **OpenAPI:** none. Every reader is a local script or library function.
- **Database:** none.
- **Events:** none.

These are the interface changes the change does make, and where each is pinned:

| Interface | Normative source | Pinned by |
|---|---|---|
| `report_io.read_report(path, *, max_bytes) -> ReportRead{state: missing\|unreadable\|ok, path, text, reason, mtime}`; never raises | design D1, D2; spec "Report Reads Fail Closed" | `skills/validate-feature/scripts/tests/test_report_io.py` |
| `gate_logic.check_phase_status` may return `unreadable`; the CLI exits 1 with `HALT: <path>: <reason>` | design D3; spec "Unreadable Phase Status" | `skills/validate-feature/scripts/tests/test_gate_logic.py` |
| `pre_merge_gate(..., _preread=None)`, keyword-only and private | design D5 | `skills/expedite/scripts/tests/test_expedite.py` |
| `rework_report.ReworkReportUnreadable(OSError)` | design D4 | `skills/validate-feature/scripts/tests/test_rework_report.py` |
| `goal_gate.REASON_REPORT_UNREADABLE`, `evidence.report_unreadable_reason` | design D6; spec "Goal Gate Refuses an Unreadable Report" | `skills/tests/autopilot/test_goal_gate.py` |
