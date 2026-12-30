# Custom Database Models

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span>

Protean auto-generates database models for every aggregate and entity, and for
every projection stored in a database rather than a cache. Custom database models let you override the default storage schema when
you need adapter-specific tuning, custom table names, Elasticsearch analyzers,
or a different model for each database type.

---

## When to use custom models

Most applications **don't need** custom models. Use them when:

- You need to override the table or collection name
- You need adapter-specific field types (e.g., Elasticsearch `Text`
  with a custom analyzer)
- One aggregate runs on different database types in different deployments
  (e.g., PostgreSQL in one, Elasticsearch in another), and each needs its
  own model
- You need partial field mapping (persist only a subset of fields)

If your fields map 1:1 to standard database types, the auto-generated
model is sufficient.

---

## Defining a custom model

Declare a class on the `DatabaseModel` base with `part_of`:

```python
--8<-- "guides/change-state/database-models/001/domain.py:import"
--8<-- "guides/change-state/database-models/001/domain.py:custom_model"
```

### Overriding field types

Map aggregate fields to adapter-specific types:

```python
--8<-- "guides/change-state/database-models/002/domain.py:field_types"
```

### Partial field mapping

A model can map fewer fields than the aggregate. Protean auto-generates the
mapping for each field the model leaves out:

```python
--8<-- "guides/change-state/database-models/003/domain.py:partial"
```

### Renaming a stored column

A model renames the stored column or document field of an attribute in the
form its adapter reads. The model sets `database_type` to that adapter's
database type:

| Adapter | Rename form |
| --- | --- |
| SQLAlchemy (PostgreSQL, SQLite, SQL Server, MySQL) | `name = sa.Column("full_name")` or `name = orm.mapped_column("full_name")` |
| Memory, Elasticsearch | `name = "full_name"` |

Every query, sort and index keeps the domain name, on every adapter. With the
model below, `filter(name="Ann")` reads the `full_name` column, and
`filter(full_name="Ann")` raises `KeyError`.

The memory adapter keeps each record under its stored names. `protean ir diff`
applies its stored-name rules to a memory model too, so it can report the
rename as a
[breaking `stored_name_changed`](../../reference/compatibility/index.md#stored-names).

```python
--8<-- "guides/change-state/database-models/005/domain.py:rename"
```

A model declares a rename under a field name, a link attribute such as
`order_id`, or the attribute of a value object field, such as
`shipping_address_city`.

A SQLAlchemy column that states no type takes the type and length of the
field. A column takes `nullable` and `unique` from the field when the
declaration leaves them out. A trait the column states wins.
`sa.Column("full_name", sa.Text, nullable=True)` stores `TEXT` and accepts
NULL. The column of an identifier field is always the primary key, even when
it states `primary_key=False`. A column with no name, such as `sa.Column(sa.Text)`, renames
nothing and takes no trait from the field. It keeps the SQLAlchemy defaults, so
it accepts NULL unless it states `nullable=False`.

`stored_names()` returns the stored name of each attribute, keyed by domain
name. It reads no database. For the model above it returns
`{"id": "id", "name": "full_name", "email": "email"}`. A value object
attribute takes the key `<field>__<attribute>`, such as
`shipping_address__city`. The link of a child takes the key `<parent>_id`, such
as `order_id`, when an annotated field of the parent with no `via` holds the
child. A `HasMany` or `HasOne` field and `_version` have no entry. Call
`stored_names()` after `domain.init()` for a model of a child entity, because
`domain.init()` adds and names the links of the child. Call it after
`domain.init()` also when `part_of`, or a value object field of the target,
names its class by a string.

---

## Class keywords

The [`DatabaseModel`](../../reference/domain-elements/element-bases.md#database-model)
reference lists each class keyword it accepts.
[Multi-database deployment](#multi-database-deployment) covers `database_type`.

```python
--8<-- "guides/change-state/database-models/001/domain.py:options"
```

---

## Multi-database deployment

Register multiple models for the same aggregate, each targeting a
different database type:

```python
--8<-- "guides/change-state/database-models/004/domain.py:multi_database"
```

An aggregate is stored in one provider, set with its `database` option. Its
repository uses the model whose `database_type` matches that provider's database
type. For example, `Customer` above uses `CustomerSearchModel` on Elasticsearch
and `CustomerWriteModel` on PostgreSQL. The aggregate is not written to both.

---

## Validation rules

- Each name a model declares must be a field of the aggregate or a stored
  attribute, such as `shipping_address_city` or `order_id`. Any other name
  raises `IncorrectUsageError`.
- A model of a child entity can also declare a link that `domain.init()` adds
  to the child, such as the `lead_id` of an annotated parent field with
  `field(via="lead_id")`.
- Protean checks the names and renames of a model when the model registers. The
  check on the column type of a link, described below, runs once the child has
  its links. The other checks wait for the next `domain.init()` or
  `domain.check()` in two cases:
    - `part_of`, or a value object field of the target, names its class by a
      string.
    - A model of an entity declares a name that the entity does not have, and
      Protean has not yet added the links of the entity. The name can be one of
      those links.
- `domain.init()` and `domain.check()` add the links. After either one, an
  unknown name on a new model raises at registration when `part_of` is a class.
  The checks wait again after an aggregate or an entity registers, because its
  fields can add a link. They also wait after `domain.close()`, which removes
  the links. The next `domain.init()` or `domain.check()` adds them again.
- A model can have fewer fields than the aggregate (partial mapping).
- Protean raises `IncorrectUsageError` when a model renames an attribute and
  leaves `database_type` unset.
- Protean raises `IncorrectUsageError` when a model renames a field that sets
  `referenced_as`, gives two attributes one stored name, or renames an
  attribute to an empty name. `domain.init()` and `domain.check()` run the
  check again once each child entity has its links.
- A model renames a link under the name the link has on the child. An annotated
  field of `Author` names the link `author_id`, or the name that `via` sets,
  such as `field(via="writer_uuid")`.
- A rename of `author_id` raises `IncorrectUsageError` when `via` names the
  link `writer_uuid`, unless another field of `Author` links the child through
  `author_id`. When the identifier of `Author` is `code`, an annotated field
  with no `via` still names the link `author_id`. Protean then accepts a
  rename or a typed column of `author_code` in two cases: the child has a plain
  field of that name, or another field of `Author` links the child through
  `author_code`. In any other case it raises `IncorrectUsageError`.
- A model sets the column type of a link under the same name as a rename. When
  an annotated field of `Author` sets `via="writer_uuid"`, declare
  `writer_uuid = sa.Column(sa.String(40))`. A type declared for `author_id`
  raises `IncorrectUsageError`, unless another field of `Author` links the child
  through `author_id`. When the identifier of `Author` is `code`, the same rule
  covers a type declared for `author_code`. `domain.init()` and `domain.check()` raise the error. For
  a model registered after either one, registration raises it when `part_of` is
  a class.
- The `via` of a `HasMany` or `HasOne` field names a link only when the child
  declares a field of that name. With no such field, the link keeps its default
  name, and a model renames `author_id`.
- Protean raises `IncorrectUsageError` when a model renames a field that
  stores no attribute of its own name: a `HasMany`, `HasOne` or `Reference`
  field, or a value object field. Rename the attribute the field stores, such
  as `order_id` or `shipping_address_city`.
- Protean raises `IncorrectUsageError` when a model for an aggregate
  renames an attribute to the name the adapter stores `_version` under:
  `_version` on SQLAlchemy and memory, `entity_version` on Elasticsearch. An
  entity or a projection stores no `_version`, so the check skips its model.
- Protean raises `IncorrectUsageError` when an Elasticsearch model renames
  an attribute to the name of an Elasticsearch metadata field, such as
  `_version`, `_id` or `_source`.
- Protean raises `IncorrectUsageError` when a SQLAlchemy model declares a
  string, such as `name = "full_name"`. Use `sa.Column("full_name")`.
- Protean raises `IncorrectUsageError` when a model inherits a rename
  string from a database model it subclasses. Declare the attribute again on
  the class the domain registers. That class cannot store an attribute under
  the name of the base's string, such as `email = "name"` when the base
  declares `name = "full_name"`.
- A projection stored in a cache takes no database model. A model for
  one raises `IncorrectUsageError`. Registration raises when the model
  names the projection as a class and the projection already has its
  cache. `domain.init()` or `domain.check()` raises in every other case.

---

!!! seealso "See also"
    - [Adapters Reference](../../reference/adapters/index.md): Provider-specific
      configuration and field types.
    - [Write a Database Adapter](../write-an-adapter/database.md):
      Add a database adapter to Protean.
