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

- **[Memory provider](../../reference/adapters/database/memory.md#overview)**: Rows are kept under
  `crm_customers`, where they were kept under `customer`.
- **`has_table()`**: Looks for `crm_customers` on the SQL providers.
- **[`protean schema render --indexes`](../../reference/cli/schema.md#protean-schema-render)**: The
  statements, the default index names and the output file name `crm_customers`.
- **Elasticsearch**: The refresh after `delete_all()` and `delete_top()`
  targets the index the delete used. A model that subclasses `ElasticsearchModel` and
  declares no inner `Index` used to read and write with no index name. It now
  [takes one from its `schema_name`](../../reference/adapters/database/elasticsearch.md#namespace-prefixing).

### Who is affected

- **Projects that applied rendered index DDL for an aggregate whose custom
  model sets `schema_name`**: The earlier output named the aggregate's table, which the SQL
  providers never created. Render the DDL again and apply it.
- **Elasticsearch models that subclass `ElasticsearchModel` with no inner
  `Index`**: Create the named index with `protean db setup`, then reindex the
  data into it.
