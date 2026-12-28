## ADDED Requirements

### Requirement: Parse Key-Value Lines

The parser SHALL return one entry per `key = value` line.

#### Scenario: Plain line is parsed

- **WHEN** the input is `a = 1`
- **THEN** the result is `{"a": "1"}`

#### Scenario: Malformed line is rejected

- **WHEN** the input is `a 1`
- **THEN** the parser raises `ParseError` naming line 1

### Requirement: Strip Comments

The parser SHALL ignore text after `#`.

#### Scenario: Trailing comment is ignored

- **WHEN** the input is `a = 1  # note`
- **THEN** the result is `{"a": "1"}`
