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

- Model fields **must be a subset** of the aggregate's fields. Defining
  a field that doesn't exist on the aggregate raises `IncorrectUsageError`.
- A model can have fewer fields than the aggregate (partial mapping).
- A model cannot add fields not present on the aggregate.
- A projection stored in a cache takes no database model. A model for
  one raises `IncorrectUsageError`. Registration raises when the model
  names the projection as a class and the projection already has its
  cache. `domain.init()` raises in every other case.

---

!!! seealso "See also"
    - [Adapters Reference](../../reference/adapters/index.md): Provider-specific
      configuration and field types.
    - [Custom Databases](../../reference/adapters/database/custom-databases.md):
      Building your own database adapter.
