---
section: true
order: 460
checklist: migrate-data
---
## A load checks every stored value

A database load and a projection cache read build each element in the
[rebuild mode](../../reference/domain-elements/object-model.md#rebuild-mode) of `from_dict`.
The build generates no identity and fills no time field from the clock. It
raises `ValidationError` for an identifier, a `timestamp()` field or a required
`auto()` field that has no stored value. This load reads a row whose `placed_at`
column is empty:

```python
# fragment
domain.repository_for(Order).get(order_id)
# ValidationError: {'placed_at': ['Input should be a valid datetime']}
```

As in 0.18, a stored value that breaks a field check or a `post` invariant also
raises `ValidationError` on a load. The 36-character limit on a UUID identifier
does not apply to a load.

The build turns each nested dict into its value object before the `before`
validators of the outer field run. A `before` validator on a
`list[LineTag]` field that renames a key of a stored dict therefore no longer
sees the dict.

The event store builds an aggregate from its snapshot in the same way. It
discards a snapshot that breaks a check or holds no value for a `timestamp()`
field, and replays the aggregate from its events.

### Correct the stored data

1. Load every row of each aggregate and projection on a copy of the production
   database, and collect each `ValidationError`.
2. Write a data migration that corrects the rows, or loosen the rule that
   refuses them.
3. Fill the column of each `timestamp()` or `auto()` field you added since the
   rows were stored.
4. If a `before` validator rewrites the stored dicts of a value object field,
   rewrite those dicts in a data migration. Then remove the validator.
5. Delete the cached entries of a projection that gained a `timestamp()` or
   `auto()` field, and rebuild the projection. An entry cached before the field
   existed raises on each read.

### Rebuild an object from `to_dict()`

`type(obj)(**obj.to_dict())` raises `TypeError` when the class has an
`init=False` field. Pass the dict to `from_dict` with `rebuild=True`:

```python
# fragment
# Before
copy = Order(**order.to_dict())

# After
copy = Order.from_dict(order.to_dict(), rebuild=True)
```

See [rebuild mode](../../reference/domain-elements/object-model.md#rebuild-mode) for the keys
it takes.
