# Add kanban-viz UI property tests

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-kanban-viz-ui-property-tests`
> Effort: M
> Priority: 6

## Summary

Add Bombadil property tests for apps/kanban-viz that drive the page with generated actions and check TypeScript specifications covering no uncaught exception or console error, each task in exactly one column, counts equal to cards shown, and filters never showing a non-matching card. Bombadil is a pinned dev dependency of the app, and a thin repository skill points to the guides shipped in the binary instead of copying them. Failures are written in the roadmap's shared fault-report format.

## Dependencies

- None

## Acceptance Outcomes

- apps/kanban-viz has a Bombadil specification with at least four properties and a script that runs it against the app served with fixture data.
- A deliberately introduced defect, a card rendered in two columns, is caught by the run.
- A failing run writes a fault report containing the action sequence that reproduces it.
- The run is on demand and scheduled, and does not block per-push CI.
- Bombadil is a pinned dev dependency of apps/kanban-viz, and a repository skill under skills/ points to the bombadil skill show commands without copying the guide text.

## Rationale

apps/kanban-viz is the only user interface in the repository and has component tests only. This extends property assurance to the UI; it is independent of the other items and has the lowest priority.
