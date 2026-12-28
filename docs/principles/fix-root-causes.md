---
id: fix-root-causes
title: Fix root causes
applies_when: You fix a bug, a failing test or a CI break, or review a diff that does.
bar: The diff changes the code that produced the wrong behaviour and adds a test that fails without it; a retry, skip, sleep, wider except or looser assertion alone is not a fix.
---

# Fix root causes

## When it applies

Any change whose purpose is to make something that was failing stop failing.

## The bar

The diff changes the code that produced the wrong behaviour and adds a test that
fails without that change. A retry, a skip, a sleep, a broadened `except` or a
loosened assertion, on its own, is not a fix.

## How to check

- Name the line that produced the wrong behaviour. It, or the code that feeds
  it, is in the diff.
- Revert the non-test part of the diff. The new test fails.
- If the diff adds a retry, skip, xfail, sleep or wider exception handler, the
  PR says why the cause cannot be fixed here and links the follow-up.

## Why

Symptom fixes hide the failure from the next reader and from CI, while the
cause stays in place.

No registry rule enforces this principle today.
