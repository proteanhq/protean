---
section: true
order: 120
checklist: migrate-data
---
## A database model's `schema_name` names its table

A database model can set `schema_name`, as in
`class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers")`. The
SQL providers already stored rows in that table. Protean now reads the
model's `schema_name` in every other place that names the table.

- **Memory provider**: Rows are kept under `crm_customers`, where they were
  kept under `customer`.
- **`has_table()`**: Looks for `crm_customers` on the SQL providers.
- **`protean schema render --indexes`**: The statements name `crm_customers`,
  the default index name is `ix_crm_customers_email`, and the output file is
  `crm_customers.indexes.<dialect>.sql`. For the `mariadb` dialect, the
  renderer reads the model registered for `mysql`.
- **Elasticsearch**: The refresh after `delete_all()` and `delete_top()`
  targets the index the delete used. A model that subclasses
  `ElasticsearchModel` and declares no inner `Index` takes its index name from
  its `schema_name`, or from the aggregate's schema name when the model sets
  none. `NAMESPACE_PREFIX` applies to either name. Such a model used to read
  and write with no index name.

### Who is affected

- **Projects that applied rendered index DDL for an aggregate whose custom
  model sets `schema_name`**: The earlier output named the aggregate's table, which the SQL
  providers never created. Render the DDL again and apply it.
- **Elasticsearch models that subclass `ElasticsearchModel` with no inner
  `Index`**: Create the named index with `protean db setup`, then reindex the
  data into it.
