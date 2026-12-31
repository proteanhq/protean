---
section: true
order: 260
checklist: migrate-data
---
## Optional value objects get nullable columns

The SQL adapter stores each field of a value object in its own column. It
used to set each column's nullability from the inner field alone. So a
required field of an optional value object got a NOT NULL column, and saving
the aggregate with no value object raised `IntegrityError`. This 0.18 code
shows the case:

```python
# fragment
class Money(ValueObject):
    amount = Float(required=True)
    currency = String(max_length=3)


class Order(Aggregate):
    customer = String(required=True)
    discount = ValueObjectField(Money)
```

On SQLite, the error read:

```text
sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) NOT NULL constraint failed: order.discount_amount
```

A column is now NOT NULL only when the value object field and the inner
field are both required, and the value object field's annotation does not accept
`None`. The rule holds for aggregates, entities and projections. A value object
nested in another value object is stored in one column, and that column is
nullable when any value object field above it is
optional. The value object's own validation still rejects a `Money` with no
`amount`.

- **New deployments**: Nothing to do. Tables Protean creates on 0.19 get
  nullable columns for the fields of an optional value object.
- **Existing deployments**: Protean does not change an existing table, so its
  columns stay NOT NULL. Saving the aggregate with no value object still
  raises `IntegrityError`. Generate a migration, review it, and apply it. A
  project with no `migrations/` folder runs `protean db init` first, as
  [Adopt migrations on an existing database](../compose-a-domain/schema-migrations.md#adopt-migrations-on-an-existing-database)
  shows:

```shell
protean db migrate -m "make optional value object columns nullable"
protean db upgrade
```

Alembic autogenerate detects a change in a column's nullability, so the
generated migration alters each affected column.
