---
section: true
order: 270
checklist: migrate-data
---
## A value object field takes only a value object

An aggregate, an entity or a projection accepted a value object's column names
as keywords and attributes. `Order(shipping_address_city="Pune")` built the
`Address`, and `order.shipping_address_city` read its `city`.

A column name now raises `ValidationError` as a keyword or an assignment. The
error says which object to pass:

```python
# fragment
Order(shipping_address_city="Pune")
# ValidationError: {'shipping_address_city': ['Pass shipping_address=Address(...) instead']}
```

Reading `order.shipping_address_city` raises `AttributeError`. Pass and read
the value object instead:

```python
# fragment
# Before
order = Order(shipping_address_city="Pune")
city = order.shipping_address_city

# After
order = Order(shipping_address=Address(city="Pune"))
city = order.shipping_address.city
```

To change one inner field, assign a new value object, as in
`order.shipping_address = Address(city="Mumbai")`. A dict of the value object's
fields [also raises](#a-constructor-refuses-a-dict-where-an-object-is-expected).

The column names stay in the database. A repository filter names the
attribute by its path, as in `filter(shipping_address__city="Pune")`. See
[Queries and indexes take domain names](#queries-and-indexes-take-domain-names).
To find a child by its value object, compare the whole value, as in
`next(line for line in order.lines if line.return_address == Address(city="Pune"))`.

These rules apply to every field annotated with a value object, such as
`Address` or `Address | None`:

- `Domain.init()` raises `IncorrectUsageError` when two fields store a column
  with the same name. The check covers a declared field, an internal field
  such as `_version`, and a column of another value object field. Two inner
  fields of one value object that a database model stores under one name raise
  `IncorrectUsageError` too, when the domain registers the model or at
  `Domain.init()`. Rename one of the fields, or give each its own stored name in the
  [database model](../change-state/database-models.md#renaming-a-stored-column).
- An `Index` that names the value object field raises `IncorrectUsageError`
  at `Domain.init()`. The message lists the paths to name instead.
- Saving a subclass of the declared value object raises
  `IncorrectUsageError` when the subclass adds fields, because the added
  fields have no column. Assign the declared class, or declare the field with
  the subclass.

A value object declared by annotation, as in
`shipping_address: Address | None = None`, is now stored in one column per
inner field. The SQL adapters used to store it pickled in one column. The
Elasticsearch adapter used to store it under one `shipping_address` key, and now
stores keys such as `shipping_address_city`.

The new storage changes these behaviours of an annotated value object:

- With `field(unique=True)`, the repository checks before each save that no other
  record holds the same value. The check also covers a field that 0.18 code
  declares as `ValueObject(Email, unique=True)`. After the rewrite, that field
  rejects a second record with the same value.
  [A unique value object gets a database constraint](#a-unique-value-object-gets-a-database-constraint)
  states when a SQL database enforces the uniqueness too.
- A query must name an attribute by its path, as in
  `filter(shipping_address__city="Pune")`. `filter()`, `order_by()` and
  `only()` raise `KeyError` for the field name `shipping_address`.
- A value object whose type accepts `None`, such as `Address | None`, loads as
  `None` when every one of its columns is empty. A saved `Address()` with
  every field `None` used to load as that `Address()`, and now loads as
  `None`. A type that refuses `None`, such as `Address`, still loads the
  `Address()`.

- **New deployments**: Nothing to do.
- **Existing SQL deployments**: Move the data from each pickled column into
  the new columns:

    1. Run `protean db migrate -m "store annotated value objects in columns"`.
       The generated revision adds the new columns and drops the pickled
       column.
    2. Edit the revision. Add each new column as nullable, copy the data,
       set `NOT NULL` on each column that the generated revision declares
       NOT NULL, and then drop the pickled column. The pickled column holds a Python pickle, so copy
       in Python: read each row, unpickle the value object, and write its
       fields to the new columns.
    3. Run `protean db upgrade`.

- **Existing Elasticsearch deployments**: Reindex each index that holds an
  annotated value object. Move each field under the old `shipping_address`
  key to its own key, such as `shipping_address_city`.

`protean upgrade` rewrites a 0.18 declaration such as `ValueObject(Address)`.
Change each keyword and attribute use by hand, as the example shows.
