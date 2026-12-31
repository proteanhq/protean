---
table: cli
order: 110
---
**`protean check` reports an Enum field compared with a raw value**

`protean check` reports the warning `ENUM_COMPARED_WITH_RAW_VALUE` for each method comparison of an Enum field with a raw value, such as `self.status == "shipped"`.
The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.

---fix---

Compare the field with the member the message names, such as `self.status == OrderStatus.SHIPPED`, or suppress the finding.
See [Fitness functions](../../reference/fitness-functions.md#enum-compared-with-raw-value).
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
