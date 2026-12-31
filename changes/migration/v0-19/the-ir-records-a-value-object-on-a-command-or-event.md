---
table: ir-and-schemas
order: 210
---
**The IR records a value object on a command or event**

Against an old baseline, `protean ir diff` reports a field of a command or event that holds a value object as a breaking type change from `String`.
Under `strictness = "strict"`, it exits 1.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Register the new generated schemas with every registry and consumer that holds the old ones.
