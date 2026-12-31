---
table: cli
order: 190
---
**The teaching skills declare money as `Decimal`**

The skills declare a money field as `Decimal` with `field(precision=19, scale=4)`, where most 0.18 skills used `Float`.
Code that an agent adds next to a `float` amount can raise `TypeError`, because Python does not combine a `Decimal` with a `float`.
A `Decimal` field at scale 4 rejects a value with more than four decimal places.

---fix---

Existing code needs no change.
To move a field from `float` to `Decimal` on a relational database, write a migration that changes the column to a numeric type.
Write a factor as `Decimal("0.08")`, and compare a total with `Decimal("59.98")`.
See [`decimal.Decimal`](../../reference/fields/simple-fields.md#decimal).
