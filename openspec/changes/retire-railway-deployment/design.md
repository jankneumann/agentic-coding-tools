# Design: retire the Railway deployment

### D1: the requirements describe a self-hosted deployment, not the GX-10

They name the properties that matter (no published port, an isolated tunnel, secrets
rendered before start) and not the host. Services are expected to move from the
GX-10 to an x86 host, and the requirements should survive that. Host details stay
in `deploy/gx10/README.md`.

### D2: `cloudflare` replaces `railway` as the remote profile, with no alias

`cloudflare.yaml` extends `railway.yaml` today, so the inherited settings move into
it. An alias would keep the retired name in use. An error that names `cloudflare`
costs an operator one edit.

### D3: `add_agent_keys.py` stays, without Railway

It enrolls agents without regenerating every key, and `clamp-trust-by-isolation-posture`
depends on it. It reads current values from `--from-json` and writes a mode-0600 file
in the shape `provision-coordinator.sh --import-keys` accepts:
`{"coordination_api_keys": "...", "coordination_api_key_identities": "{...}"}`.
The operator still runs the provisioning step, so the script never writes to OpenBao.

### D4: the one-time migration tools are deleted

The cutover is done, and the seed only restores into an empty database. Git history
keeps the scripts. Rolling back to the stopped Railway project does not need them.

### D5: the ignore rule for `.railway-vars.*.sh` stays

Those generated files hold live keys and may still exist in a checkout. Removing the
rule could let one be committed. The `irreversible_guard.py` Railway patterns stay
for a similar reason: the Railway project still exists.
