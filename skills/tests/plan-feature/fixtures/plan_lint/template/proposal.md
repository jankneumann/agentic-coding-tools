# Change: example-parser

## Why

Configuration files are parsed by hand in three places, and each copy handles
comments differently.

## What Changes

- Add one parser module that every caller uses.
- Remove the three hand-written copies.

## Non-Functional Requirements

| Attribute | Metric | Target | Verified by (phase) |
|-----------|--------|--------|---------------------|
| performance | parse time for a 1,000-line file | < 50 ms | Unit tests |

## Approaches Considered

### Approach 1: Shared module

Description: one module imported by every caller.

### Approach 2: Vendored library

Description: adopt an existing parser library.

### Recommended

Approach 1, because it adds no dependency.

### Selected Approach

Approach 1.

## Impact

- Affected specs: `parser`
- Code: `src/parser.py`, `tests/test_parser.py`
