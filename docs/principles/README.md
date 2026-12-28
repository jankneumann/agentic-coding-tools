# Principles

A principle is a judgement call that no single test can hold, written down
precisely enough to check. Each one lives in its own file,
`docs/principles/<id>.md`, and is short. These files are a small, checkable set.
They are not a new home for policy that already lives in the guides.

## Format

```markdown
---
id: fix-root-causes          # kebab-case; equals the file name without .md
title: Fix root causes
applies_when: <one sentence: the situation that triggers the principle>
bar: <one sentence, at most 200 characters: what a reviewer or a script checks in the diff>
rule: <optional: an id from docs/enforcement/rules.yaml>
---

# Fix root causes

## When it applies
## The bar
## How to check
## Why
```

The frontmatter keys are a closed set. `scripts/principle_files.py check`
rejects a file in any of these cases:

- a missing or empty `applies_when` or `bar`
- a bar over 200 characters
- an `id` that is not the file name
- an unknown key
- a `rule` that is malformed or is not an id in `docs/enforcement/rules.yaml`

The body headings are guidance. "How to check" should say what to look for in a
diff.

`rule` links a principle to the registry row that partly enforces it. Leave it
out when no enforcer exists. Do not invent a docs-level row just to have a link.

## Where principles are used

- **Archetype prompts.** An archetype in `agent-coordinator/archetypes.yaml` can
  list principle ids under `principles:`. Phase resolution appends one line per
  principle (its id and its bar) after the procedure-mode sentence. The block
  is capped at 1200 characters. An unknown id fails the coordinator's load.
- **Session-log citations.** A decision can cite a principle with an inline
  tag span on its line:

  ```markdown
  1. **Fix the parser instead of retrying** `principle: fix-root-causes` — rationale
  ```

  Cite a principle only after reading its file in the same session. The bar in
  the prompt is not enough.
  `python scripts/principle_files.py citations <session-log.md>` fails on an
  unknown id. Add `--transcript <session.jsonl>` and it also fails when no tool
  call in that session read the file. CI runs `citations --all` for the existence
  check.
- **AGENTS.md.** AGENTS.md carries a generated index of these files. After adding
  or renaming a principle, run `python scripts/principle_files.py render --write`.

## Adding a principle

1. Write `docs/principles/<id>.md` in the format above.
2. Run `python scripts/principle_files.py check` and `render --write`.
3. If an archetype should carry it, add the id to that archetype's `principles:`
   list. The coordinator tests check the prompt budget.
