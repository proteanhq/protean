---
table: cli
order: 140
---
**`protean check` reports cycles through shared identity types**

`protean check` reports the warning `CIRCULAR_CLUSTER_DEPENDENCY` when aggregates link to each other through shared identity types, such as `order_id: OrderId`.
In 0.18 it followed only `Reference` fields.
The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.

---fix---

Replace one direction of the cycle with a domain event or a process manager, or suppress the finding.
[Fitness functions](../../reference/fitness-functions.md#circular-cluster-dependency) lists the fields that add a link.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
