---
table: ir-and-schemas
order: 220
---
**A fact event's schemas list the fields of each child entity**

`protean schema generate` lists the fields of each child entity in the schemas of a fact event.
In 0.18, those definitions were empty, such as `message ItemValueObject { }`.
The Avro field of a child list is now an `array` with no default.
In 0.18, its type was a union of `null` and the `array`.
The committed `.protean/ir.json` is out of date, because each such field gains a `fields` map.
Generation raises `ValueError` when one schema would define two of these value objects with one fully qualified name and different fields.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Register the new generated schemas with every registry and consumer that holds the old ones.
Rename one of two entities that share a class name.
See [Nested structures](../../reference/cli/schema.md#nested-structures) and [Value objects built from an entity](../../reference/compatibility/index.md#value-objects-built-from-an-entity).
