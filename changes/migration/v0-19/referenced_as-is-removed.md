---
section: true
order: 20
checklist: migrate-data
---
## `referenced_as` is removed

No field takes `referenced_as`. `field()`, `auto()`, `timestamp()`, each field
function such as `String(...)`, and each association raise `TypeError` for the
keyword. A stored name goes on the element's
[database model](../change-state/database-models.md#renaming-a-stored-column).

`HasMany`, `HasOne` and a `ValueObject(...)` field took no stored name from the
keyword in 0.18. Deleting it there changes no stored name.
[Value objects and links](#stored-names-of-value-objects-and-links) shows how to rename
an attribute of a value object and the link of a `Reference`.

`Field` takes its options as keywords only, and so do your own subclasses of `Field`.
Pass each positional option by name.

!!! warning "Deleting the keyword alone changes the stored name"

    In the example below, Protean then reads and writes the column `name`, and the
    saved values stay in `full_name`. Add the rename to a database model in the same change.

`protean upgrade <path>` moves the `referenced_as` of a field function to the database
models. Run it, then [check the result](#check-the-result).

On PostgreSQL, MySQL, SQL Server and SQLite, the rename is a column:

```python
# fragment
# Before
class Customer(Aggregate):
    name = String(max_length=50, referenced_as="full_name")


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerPostgresqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
):
    name = sa.Column("full_name")
```

On the memory and Elasticsearch adapters, the rename is a string:

```python
# fragment
class CustomerElasticsearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
):
    name = "full_name"
```

### Value objects and links { #stored-names-of-value-objects-and-links }

- **An attribute of a value object** is stored as `<field>_<attribute>` in each
  element that embeds the value object. In 0.18, a save stored no value for
  an attribute that set `referenced_as`, and two fields of one value object shared its
  column. Each field now has its own column. To name that column, rename it on the
  model of each element, as in `home_city = sa.Column("town")`.
- **A `Reference`** stores its link as the field name followed by the target's
  identifier. To keep a stored name, rename the link, as in
  `order_id = sa.Column("parent_ref")`.
- **A link to an identifier that set `referenced_as`** took the stored name of the
  identifier. With `code = String(identifier=True, referenced_as="ref")` on
  `Basket`, the link `basket_ref` becomes `basket_code`. To keep the column, rename
  the link, as in `basket_code = sa.Column("basket_ref")`.
- **The link of a child** takes the name in `via`, as in
  `items: list["Item"] = field(via="basket_ref", default_factory=list)`.

### Query and index names

Queries and indexes take the domain name, whatever the stored name is. Change each
name that a query or an index used in 0.18:

| Declaration in the 0.18 code | Name in 0.18 | Name in 0.19 |
| --- | --- | --- |
| A field `reference` with `referenced_as="ref"` | `reference` or `ref` | `reference` |
| A `Reference` field `order` with `referenced_as="parent_ref"`, when the identifier of `Order` is `id` and you keep the `Reference` | `order` or `parent_ref` | `order_id` |
| The same field, when `protean upgrade` replaces the `Reference` with a plain field `parent_ref` | `order` or `parent_ref` | `parent_ref` |
| An attribute `city` of the value object field `destination`, with `referenced_as="town"` | `town` | `destination__city` |

A [`Record` from `only()`](#queries-and-indexes-take-domain-names) holds the value under the
field name. In 0.18, the field came back under its stored name, such as `ref`.

These declarations change the default name of the index. The second row applies when
you keep the `Reference`. After `protean upgrade` replaces it with the plain field
`parent_ref`, `Index("parent_ref")` and its default name stay the same.

| Index in 0.18 | Index in 0.19 | Default name in 0.18 | Default name in 0.19 |
| --- | --- | --- | --- |
| `Index("ref")` | `Index("reference")` | `ix_shipment_ref` | `ix_shipment_reference` |
| `Index("parent_ref")` | `Index("order_id")` | `ix_shipment_parent_ref` | `ix_shipment_order_id` |
| `Index("town")` | `Index("destination__city")` | `ix_shipment_town` | `ix_shipment_destination_city` |

To keep the existing index, pass its name, as in
`Index("reference", name="ix_shipment_ref")`.
