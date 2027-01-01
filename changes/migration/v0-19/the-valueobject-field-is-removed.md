---
section: true
order: 560
checklist: migrate-data
---
## The `ValueObject` field is removed

Importing `ValueObject` from `protean.fields` raises `ImportError`. The name
`ValueObject` in `protean` is the base class of a value object.
[Annotate a field with the value object class](../../reference/fields/container-fields.md#valueobject)
instead.

[`protean upgrade`](../../reference/cli/upgrade.md#value-objects-children-and-references)
rewrites the declarations in a class body:

```shell
protean upgrade src/
```

Before:

```python
# fragment
class Order(Aggregate):
    billing_address = ValueObject(Address, required=True)
    shipping_address = ValueObject(Address)
    stops = List(content_type=ValueObject(Address))
    depots = ValueObjectList(content_type=ValueObject(Address))
    address_book = Dict(value_type=ValueObject(Address))
```

After:

```python
--8<-- "reference/migration/v0-19/004/domain.py:after"
```

Change these uses by hand:

- **`ValueObjectList(content_type=ValueObject(Address))`**: Write
  `list[Address] = field(default_factory=list)`. The command lists this field as left
  unchanged. `ValueObjectList` now holds only plain values, such as `str`.
- **A `ValueObject(...)` call outside a class body**: Write the annotation on the
  field that uses the call.
- **The name `ValueObject` read without a call, as in `KIND = ValueObject`**: Use the
  value object class in its place. The command lists this line as left unchanged.
  Check each module with a star import, such as `from protean import *`, by hand,
  because the command can
  [leave the line out of the report](../../reference/cli/upgrade.md#associations-and-references-left-unchanged).
- **An import that no code of the module uses**: Delete it. The command can leave an
  import that another module reads or that `__all__` lists, and does not report it.
- **A class named by its module path, such as `ValueObject("shop.addresses.Address")`**:
  Write the class name alone, as in `"Address | None"`. When two value objects have
  that name, import the class.

### Differences between the field and the annotation

- **Error text of a wrong value**: A value of another type, or `None` for a
  required field, [gives `Input should be an instance of Address`](../../reference/fields/container-fields.md#annotation-form). On an aggregate, an
  entity or a projection, 0.18 gave `Value is not a valid type for this field.` for
  a wrong type and `is required` for `None`. Leaving out a required field of an
  aggregate or an entity still gives `is required`. A projection
  [now gives it too](#projections-require-their-required-value-objects).
- **Several failing `validators`**: The error holds
  [the message of the first one](../../reference/fields/arguments.md#validators). In 0.18, it held the message of each validator that raised `ValidationError`.
- **`renamed_from` on a value object field of an entity**: The value object that Protean
  [builds from the entity](../../reference/compatibility/index.md#value-objects-built-from-an-entity)
  drops it.
- **`to_dict()` of an unset field**: The result now
  [holds `None` under the field's name](../../reference/fields/container-fields.md#annotation-form).
  In 0.18, `to_dict()` of an aggregate or an entity left the name out.
- **A required value object that holds only `None`**: A saved `Address()`
  [loads as that `Address()`](../../reference/fields/container-fields.md#annotation-form). In 0.18, it loaded as `None`, and the next save of an aggregate with
  `fact_events=True` stored a `null` for the field in the fact event. See
  [Read a fact event with a `null` value object](#read-a-fact-event-with-a-null-value-object).
- **A `default`**: It applies when the code leaves the argument out. See the
  [notes on `default`](../../reference/cli/upgrade.md#value-objects-children-and-references).

### Read a fact event with a `null` value object

A fact event from 0.18 can hold `null` for a required value object whose fields are all
optional. With `address: Address`, reading that event raises `DeserializationError`, and
`from_dict(..., rebuild=True)` raises `ValidationError` for the same data. Declare the
field to accept `None`, with no default:

```python
--8<-- "reference/migration/v0-19/006/domain.py:nullable"
```

Leaving the argument out still raises `is required`. The constructor accepts `None`, and
a saved `Address()` loads as `None`, as in 0.18.

### Convert a pickled `ValueObjectList` column on SQLite

Protean 0.18 stored `ValueObjectList(content_type=ValueObject(Address))` as a pickled
list on SQLite. A `list[Address]` field reads JSON, so loading a row with a pickled value
raises `UnicodeDecodeError`. A `List(content_type=ValueObject(Address))` field already
stored JSON and needs no change.

1. Stop every process that writes to the table.
2. Back up the database file.
3. Call this function with a connection to the file. It rewrites each pickled value of the
   `depots` column as JSON, and writes an empty list where the column is `NULL`:

    ```python
    --8<-- "reference/migration/v0-19/005/convert.py:convert"
    ```

4. Start the application on 0.19.

### Load a `ValueObjectList` field that was never set

Protean 0.18 stored no list for an unset `ValueObjectList` field. Loading that row into a
`list[Address]` field raises `ValidationError` with `Input should be a valid list`. The
SQLite steps above write an empty list there. On another database, declare the field as
`depots: list[Address] | None = None`. The field then loads as `None`, as in 0.18.

### Reindex a `ValueObjectList` field on Elasticsearch

Protean 0.18 mapped `ValueObjectList(content_type=ValueObject(Address))` to the
Elasticsearch type `nested`. A new index
[maps a `list[Address]` field dynamically](../../reference/adapters/database/elasticsearch.md#field-mapping),
as an object. An index that 0.18 created keeps the `nested` type. It still loads and saves
records, and an `isnull` filter on the field treats every record as `None`, as in 0.18.

To make `depots__isnull` find the right records,
[recreate the index and reindex](#reindex-an-elasticsearch-index). Change your own
Elasticsearch `nested` queries on the field to plain queries at the same time, because
Elasticsearch refuses a `nested` query on an object field.
