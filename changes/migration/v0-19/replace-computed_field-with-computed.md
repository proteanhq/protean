---
section: true
order: 150
checklist: migrate-data
---
## Replace `@computed_field` with `@computed`

A Pydantic `@computed_field` on a domain class raises `IncorrectUsageError`.
`@computed` from `protean.fields` replaces it, and takes the place of
`@property` too.

```python
# fragment
# Before
from pydantic import computed_field


class Order(Aggregate):
    price: Decimal
    quantity: int

    @computed_field
    @property
    def total(self) -> Decimal:
        return self.price * self.quantity


# After
from protean.fields import computed


class Order(Aggregate):
    price: Decimal
    quantity: int

    @computed
    def total(self) -> Decimal:
        return self.price * self.quantity
```

`protean upgrade --check <path>` reports a `@computed_field` as
`OLD_COMPUTED_FIELD`. [Computed fields](../../reference/cli/upgrade.md#computed-fields) says
which forms it does not report. The command leaves the method unchanged, so
replace each one by hand:

1. On an event, remove `@computed_field` and keep `@property`, because an event
   [refuses `@computed`](../../reference/fields/defining-fields.md#computed-fields). Keep `@property` also on a value object that an event holds.
2. On any other element, use `@property` when no code needs the value in
   `to_dict()`, in a message or in the database. 0.18 left the value out of
   those three too.
3. Otherwise, use `@computed`, and annotate the return type. `to_dict()` and
   message payloads now include the value.
4. On a SQL database, add the new column with a migration. The column is empty in
   the rows saved earlier, so a query on it misses them
   [until a save writes the row](../../reference/fields/defining-fields.md#computed-fields). To fill the column, compute the value in SQL in the migration, or
   load each aggregate, assign a field to itself and save the aggregate. For the
   column of a child entity, assign a field of each child to itself, because a save
   [writes only the children that changed](../../reference/fields/association-fields.md#saving-child-entities). Pick a plain
   `str` or number field that has neither `frozen=True` nor `transitions`.
5. Replace each `model_dump()` or `model_dump_json()` call that reads the value.
   In 0.18, both included a `@computed_field`. In 0.19, both
   [leave out a `@computed` value](../../reference/fields/defining-fields.md#computed-fields) and a
   `@property` value. `to_dict()` includes a `@computed` value.

See [Computed fields](../../reference/fields/defining-fields.md#computed-fields) for the rules
on the method.
