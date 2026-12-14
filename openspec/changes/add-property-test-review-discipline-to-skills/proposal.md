# Add property-test review discipline to skills

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-property-test-review-discipline-to-skills`
> Effort: L
> Priority: 4

## Summary

Adapt the method of the hegel and hegel-review skills into this repository's own skills as a property-testing reference file and a review checklist, keeping Hypothesis as the engine. Add an adversarial derivation step in which a single reviewer agent receives the implementation and its contract but not the tests, and the difference from the tested property set becomes review findings.

## Dependencies

- None

## Acceptance Outcomes

- The test-driven-development skill links to a property-testing reference file, and its SKILL.md does not grow in line count.
- The parallel-review-implementation skill applies the checklist when a diff adds or changes Hypothesis tests, and its findings validate against review-findings.schema.json.
- A fixture test using a three-value sampled_from generator and a type-only assertion yields a narrowed-generator finding and a weak-oracle finding.
- The adversarial reviewer's prompt, as built by the dispatcher, contains the implementation and contract and none of the test files.
- Text adapted from hegeldev/hegel-skill carries its MIT attribution and licence notice.

## Rationale

Current generators draw from three keys and three agents, oracles assert only types, no property tests the reject direction, and nobody other than the author reviews the properties. Putting the discipline into the skills makes every later property test in this roadmap and beyond reviewable against one checklist.
