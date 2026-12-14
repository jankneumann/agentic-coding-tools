---
id: test-behaviour-not-wiring
title: Test behaviour, not wiring
applies_when: You add or change a test, or review a diff that claims test coverage for a behaviour.
bar: A test that would still pass if the imports under test returned undefined is not a behaviour test; each new test must fail when the behaviour it names is broken.
rule: vacuous-worker-result-rejected
---

# Test behaviour, not wiring

## When it applies

Every time a test is added or changed, and every time a review or a work-package
result counts a test as evidence that something works.

## The bar

A test that would still pass if the imports under test returned `undefined`
(or `None`, or a no-op stub) is not a behaviour test. Each new test must fail
when the behaviour it names is broken.

## How to check

- Read each new assertion and ask what it observes. Asserting that a function
  was called, that a mock received arguments, or that a module imports is
  wiring. Asserting an output, a state change or an error for a given input is
  behaviour.
- Mutate the code under test (return a constant, drop the branch) and run the
  test. If it still passes, it does not test the behaviour.
- A result with zero verification steps proves nothing either. That case is
  enforced by `vacuous-worker-result-rejected` in
  `docs/enforcement/rules.yaml`.

## Why

A suite of wiring tests stays green while the feature is broken, and it makes
the absence of evidence look like a pass.
