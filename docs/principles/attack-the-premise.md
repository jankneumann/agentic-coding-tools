---
id: attack-the-premise
title: Attack the premise
applies_when: Two fixes for the same failure have not worked and they rest on the same assumption.
bar: After 2 failed fixes that share a premise, write down the premise plus a census script that tests it across every instance before trying a third fix.
---

# Attack the premise

## When it applies

A second fix for the same failure has just failed, and both fixes assumed the
same thing about the cause: which component is wrong, which input triggers it,
which environment it happens in.

## The bar

After 2 failed fixes that share a premise, write down the premise, plus a census
script that tests it across every instance, before trying a third fix.

## How to check

- The session log or PR names the premise in one sentence.
- The diff, or the session's committed artifacts, contain the census: a script
  that enumerates every instance (every caller, every failing run, every config)
  and reports which ones the premise holds for.
- The third fix cites what the census found.

## Why

Two failures from one assumption are evidence against the assumption. A third
fix built on it is a guess. A census replaces the guess with a count.

No registry rule enforces this principle today.
