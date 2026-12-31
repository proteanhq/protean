---
table: cli
order: 100
---
**`protean check` reports a `__post_init__` method**

`protean check` reports the warning `POST_INIT_NEVER_CALLED` for each concrete aggregate, entity, value object, command, event, query, projection and process manager that defines or inherits `__post_init__`.
The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.

---fix---

Move each validation rule and other setup out of the method, as [the rule's page](../../reference/fitness-functions.md#post-init-never-called) shows for each element kind, or suppress the finding.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
