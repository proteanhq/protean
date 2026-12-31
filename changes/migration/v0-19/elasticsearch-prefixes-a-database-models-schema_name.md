---
section: true
order: 440
checklist: migrate-data
---
## Elasticsearch prefixes a database model's `schema_name`

**Breaking, every Elasticsearch database that sets `NAMESPACE_PREFIX` and has a
database model with its own `schema_name`.** Before 0.19, the Elasticsearch
provider used the `schema_name` of a database model that does not subclass
`ElasticsearchModel` as the index name with no prefix. The provider now adds
the prefix to that name, as it does to a derived name. Under the prefix `prod`, a model with `schema_name="customer_index"`
reads and writes the index `prod_customer_index`, where it used
`customer_index` before.

An `ElasticsearchModel` that declares an inner `Index` class with a `name`
keeps that name as given, with no prefix.

### How to upgrade

Pick one of these for each such model:

1. Reindex the existing data from `customer_index` into `prod_customer_index`
   with the Elasticsearch reindex API before you deploy.
2. Keep the old index. Declare an inner `Index` class on an `ElasticsearchModel`
   with `name = "customer_index"` in place of `schema_name`.
