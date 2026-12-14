# Contracts: add-rule-to-enforcer-registry-with-expiring-waivers

No contract sub-types apply to this change:

- **OpenAPI:** none — the registry tooling is a local CLI with no HTTP surface.
- **Database:** none.
- **Events:** none.

The interfaces this change introduces are the registry file schema
(`docs/enforcement/rules.yaml`, `schema_version: 1`), the inline waiver syntax,
and the `enforcement_registry.py` / `prove_enforcer.py` CLIs. They are specified
normatively in `specs/enforcement-registry/spec.md`, documented for readers in
`docs/enforcement/README.md`, and pinned by `skills/tests/enforcement/`. Their
planned consumers (ri-06 principle files, ri-07 plan linter, intervention
records citing `rule_id`) are not built yet, so a separate schema file would have
no reader today.
