---
section: true
order: 10
---
## Stored names, table names and SQL indexes move to a database model

`protean upgrade <path>` moves `schema_name`, `Index.from_sql(...)` and the
`referenced_as` of a field function from each element to its
[database models](../../reference/cli/upgrade.md#database-models). The tables and columns keep their
names. The examples use PostgreSQL.

The command drops the `referenced_as` of a value object that no aggregate, entity or
projection holds in a field of its own. It looks for the holders under the
[project root](../../reference/cli/upgrade.md#where-each-class-gets-its-domain). When no
`pyproject.toml` exists at or above `<path>`, pass the folder that holds every module of
the project.

[`referenced_as` is removed](#referenced_as-is-removed) shows the new form of a stored
name.

A table name becomes an option of the model with no `database_type`:

```python
# fragment
# Before
class Customer(Aggregate, schema_name="crm_customers"):
    name = String(max_length=50)


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass
```

An SQL index becomes an entry in the `indexes` of the model:

```python
# fragment
# Before
class Customer(
    Aggregate,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_name ON customer (name)")],
):
    name = String(max_length=50)


# After
class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_name ON customer (name)")],
):
    pass
```

### Check the result

1. Fix each `OLD_REFERENCED_AS`, `OLD_ELEMENT_SCHEMA_NAME` and
   `OLD_ELEMENT_RAW_INDEX` line that the command prints as left unchanged. The
   [`protean upgrade` reference](../../reference/cli/upgrade.md#stored-names-table-names-and-indexes-left-unchanged)
   lists the reasons.
2. When another module registers the element, such as a test module that calls
   `test_domain.register(Customer)`, register each new model there too.
3. Run `protean db check` against a database that holds the old tables.
