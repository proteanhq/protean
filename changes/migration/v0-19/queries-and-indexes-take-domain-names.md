---
section: true
order: 330
checklist: migrate-data
---
## Queries and indexes take domain names

Every query, sort and index names the attributes of the domain. A stored name
raises an error, on every adapter:

```python
# fragment
shipments.query.filter(destination_city="Pune")
# KeyError: "`destination_city` on `Shipment` is a stored name, and a query
# takes the domain name: `destination__city`"
```

Change each name by this table:

| Attribute in the 0.18 code | In 0.18 | In 0.19 |
| --- | --- | --- |
| A value object's attribute | `destination_city` | `destination__city` |
| A `Reference` field `order`, when the identifier of `Order` is `id` | `order` or `order_id` | `order_id` |
| A `Reference` field `order`, when the identifier of `Order` is `order_code` | `order` or `order_order_code` | `order_order_code` |
| The link of a child, when the identifier of `Order` is `order_code` and you change `items = HasMany(Item)` to `items: list[Item]` with no `via` | `order` or `order_order_code` | `order_id` |

[Query and index names](#query-and-index-names) lists the names of a field that set
`referenced_as`. A query still names every other plain field by its field name. When
two fields of a parent reach one child class through separate links, a query names
each link by its own name, such as `lead_id` and `backup_id`. `raw()` queries still
name the stored columns.

```python
# fragment
# Before
shipments.query.filter(destination_city__startswith="Pu").order_by("-destination_city")
Index("carrier", "destination_city")

# After
shipments.query.filter(destination__city__startswith="Pu").order_by("-destination__city")
Index("carrier", "destination__city")
```

### Who is affected

- **`filter()`, `exclude()`, `find_by()`, `order_by()`, `only()`, `F`,
  `count()`, `update_all()`, `delete_all()`, `delete_top()` and `claim()`**
  raise `KeyError` for a stored name, an unknown name, a whole value object, a
  parent object such as `order`, or a child entity field. The error comes from the
  call that takes the name. In 0.18, an unknown name inside a positional `Q` or an
  `F` raised when the query ran. In a positional `Q` on Elasticsearch, it matched nothing.
  `only()` on a child entity field used to raise `NotSupportedError`.
- **`Index`** raises `IncorrectUsageError` at `Domain.init()` for the same
  names. The check now covers `where` as well as `fields`, `desc` and
  `include`.
- **A projection's `order_by` option** raises `IncorrectUsageError` at
  `Domain.init()` for the same names.
- **An `F` inside a collection**, as in `filter(retries__in=[F("cap")])`, raises
  `IncorrectUsageError`, at any depth of a list, tuple, set or dictionary. Pass the `F` as the whole value of a lookup such as
  `gt`.
- **An element with two attributes under one query name** raises
  `IncorrectUsageError` at `Domain.init()`. A field `ship__city` beside a value
  object `ship` with the attribute `city` is such a pair. Rename one of the
  fields.
- **A stored name that starts with `-`**, such as `reference = sa.Column("-ref")` in
  a database model, raises `IncorrectUsageError`. A leading `-` in a sort key means
  descending order.
- **A `Record` from `only()`** holds each value under its domain name, on every
  adapter.
- **Elasticsearch fields with another stored name** get one correction.
  `delete_all()` on the field deletes the matching documents. In 0.18, it matched
  nothing.

### Database index names

An index on `destination__city` gets the default name the index on
`destination_city` had, such as `ix_shipment_destination_city`, so the database
needs no change. When another attribute has the default stored name
`destination_city`, the index name keeps both underscores, as in
`ix_shipment_destination__city`.

This declaration changes the default name of the index:

| In 0.18 | In 0.19 | Default name in 0.18 | Default name in 0.19 |
| --- | --- | --- | --- |
| `Index("order")`, for a `Reference` field, when the identifier of `Order` is `id` | `Index("order_id")` | `ix_shipment_order` | `ix_shipment_order_id` |

To keep the existing index, pass its name, as in
`Index("order_id", name="ix_shipment_order")`.

`protean upgrade --check` reads the literal keys of `filter`, `exclude`, `Q`, `find_by`,
`order_by` and `only` calls. It reports a flattened name such as `destination_city` as
`STORED_NAME_QUERY_KEY`. It gives the same code to the `referenced_as` name of a field,
except on a `Reference`, `ValueObject`, `HasOne` or `HasMany` field. It reports the name of a `Reference`
field as `ASSOCIATION_NAME_QUERY_KEY`. Run it before you rewrite the source, because it
reads `referenced_as` names and `Reference` fields only from the old declarations. The
command does not report
[a name that another element declares](../../reference/cli/upgrade.md#which-names-the-rules-read),
a name in another call such as `update_all()`, or a name in an `Index`. Search the
queries and indexes in the code for each of these names, then run the tests:

- each value object field name followed by one underscore, such as
  `destination_`;
- each stored name that a `referenced_as` set;
- each `Reference` field name used as a query name, such as `filter(order=...)`.
