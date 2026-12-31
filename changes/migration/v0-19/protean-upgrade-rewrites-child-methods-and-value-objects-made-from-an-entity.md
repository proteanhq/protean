---
table: cli
order: 240
---
**`protean upgrade` rewrites child methods and value objects made from an entity**

`protean upgrade <path>` rewrites calls of `add_<field>`, `remove_<field>`, `get_one_from_<field>` and `filter_<field>` as list code, and writes the class that `ValueObjectFromEntity` or `value_object_from_entity()` built.
`--check` reports these uses as `OLD_CHILD_METHOD` and `OLD_VALUE_OBJECT_FROM_ENTITY`.
After the rewrite, removing an absent child raises `ValueError`, a lookup returns the first of several matches, and a written class raises `ValidationError` for a value outside the entity's limits.

---fix---

Review the [behaviour findings](../../reference/cli/upgrade.md#output) after a rewrite.
Change by hand each [child method call](../../reference/cli/upgrade.md#child-method-calls-left-unchanged) and each [value object use](../../reference/cli/upgrade.md#value-objects-made-from-an-entity-left-unchanged) that the command leaves.
