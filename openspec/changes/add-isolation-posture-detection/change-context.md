# Change Context: add-isolation-posture-detection

| Requirement | Design | Implementation | Verification |
|---|---|---|---|
| Independent dimensions | D1, D3 | `skills/shared/environment_profile.py` | truth-table tests |
| Boolean compatibility | D2 | compatibility property/constructor | compatibility tests |
| Cloud detection | D3 | exact Claude marker; explicit Codex declaration | marker and precedence tests |
| Worktree filesystem reads | D4 | worktree and merge entrypoints | inverse-dimension tests |

Architecture refresh was attempted but cannot analyze this skills-only repository because
its configured `src/` root does not exist; committed artifacts were untouched.

The reproduced Codex harness exposed `CODEX_CI=1`,
`CODEX_PERMISSION_PROFILE=:workspace`, and
`CODEX_SANDBOX_NETWORK_DISABLED=1` while none of the legacy filesystem markers
matched. Only the network marker is used. #622 also read the first two as proof of
filesystem isolation; the port to main removed that. Codex's source sets `CODEX_CI=1`
on every unified-exec command and `:workspace` for its default local preset, and says
the profile name "must not be treated as proof of enforcement". Local sessions would
have skipped worktree creation and passed the shared-checkout mutation guard.
