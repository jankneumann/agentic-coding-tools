# Tasks: example-parser

<!-- Task ordering: TDD test-first.
- [ ] 9.9 A commented-out task is not a task
-->

## 1. Parser

- [ ] 1.1 Write tests for the parser — plain, malformed and commented lines
  **Spec scenarios**: parser.1 (plain line), parser.2 (malformed line), parser.3 (trailing comment)
  **Contracts**: None
  **Design decisions**: D1, D2
  **Dependencies**: None
  **Files**: tests/test_parser.py

- [ ] 1.2 Implement the parser — tokenizer and comment stripping
  **Design decisions**: D2
  **Dependencies**: 1.1
  **Files**: src/parser.py

- [ ] Checkpoint: run tests, review diff, verify scope

```text
- [ ] 7.7 A task inside fenced code is not a task
```
