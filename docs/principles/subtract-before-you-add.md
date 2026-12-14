---
id: subtract-before-you-add
title: Subtract before you add
applies_when: You are about to add a module, flag, config key, layer, abstraction or dependency.
bar: Before adding a mechanism, the diff or its session log names the existing code it removed, reused or extended instead, or why none could carry the change.
---

# Subtract before you add

## When it applies

Before a new module, option, configuration key, wrapper layer, abstraction or
third-party dependency enters the codebase.

## The bar

Before adding a mechanism, the diff or its session log names the existing code it
removed, reused or extended instead, or says why none of it could carry the
change.

## How to check

- Search for the nearest existing mechanism that does part of the job. The
  session log or PR names it.
- Either the diff extends or replaces that mechanism, or the log gives the reason
  it could not.
- Net additions with no removals in a refactor are a signal to ask.

## Why

Every mechanism is a maintenance cost and one more thing to read. Two
mechanisms that do the same job drift apart.

No registry rule enforces this principle today.
