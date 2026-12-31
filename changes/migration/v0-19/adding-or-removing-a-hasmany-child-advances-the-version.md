---
table: persistence
order: 540
---
**Adding or removing a child of a list field advances the version**

A save of a state-stored aggregate that only adds or removes children of a list field [advances `_version`](../../reference/fields/association-fields.md#saving-child-entities) and refreshes its `timestamp(on="save")` fields.
When two callers each add or remove a child, the second save raises `ExpectedVersionError`, where 0.18 could store both.
With `fact_events=True`, such a save raises a fact event, also when the method raises an event of its own.

---fix---

Command and event handlers retry the conflict by default.
Elsewhere, load the aggregate again and repeat the change when `ExpectedVersionError` is raised.
Check that consumers of the fact events accept the additional events.
