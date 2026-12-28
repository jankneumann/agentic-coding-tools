---
id: build-the-lever
title: Build the lever
applies_when: You are about to repeat a check, edit or lookup by hand for the second time, or a change touches many files of one kind.
bar: No script in the diff means the principle was not applied; repeated manual work must leave behind a committed script, check or generator that does it.
---

# Build the lever

## When it applies

The second time the same manual step comes up: counting call sites, editing a
table, checking every file of a kind, regenerating a derived artifact. Also when
a fix has to be applied across many instances at once.

## The bar

No script in the diff means the principle was not applied. Repeated manual work
must leave behind a committed script, check or generator that does it, and that
the next person can run.

## How to check

- Look for a new or extended file under `scripts/`, a skill's `scripts/`, a test,
  or a generator invocation in the diff.
- A generated block with a `render --check` style drift guard counts. A one-off
  shell loop pasted into a session log does not.

## Why

Hand work is not repeatable and leaves no proof. A lever makes the next instance
cheap and makes the current one checkable.

No registry rule enforces this principle today.
