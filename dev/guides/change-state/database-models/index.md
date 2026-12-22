# Custom Database Models

DDD CQRS

Protean auto-generates database models for every aggregate and entity, and for every projection stored in a database rather than a cache. Custom database models let you override the default storage schema when you need adapter-specific tuning, custom table names, Elasticsearch analyzers, or a different model for each database type.

______________________________________________________________________

## When to use custom models

Most applications **don't need** custom models. Use them when:

- You need to override the table or collection name
- You need adapter-specific field types (e.g., Elasticsearch `Text` with a custom analyzer)
- One aggregate runs on different database types in different deployments (e.g., PostgreSQL in one, Elasticsearch in another), and each needs its own model
- You need partial field mapping (persist only a subset of fields)

If your fields map 1:1 to standard database types, the auto-generated model is sufficient.

______________________________________________________________________

## Defining a custom model

Declare a class on the `DatabaseModel` base with `part_of`:

```
class Product(Aggregate):
    name = String(required=True)
    description = Text()
    price = Float()


class ProductModel(DatabaseModel, part_of=Product, schema_name="products"):
    pass  # Empty -- just override the schema name
```

### Overriding field types

Map aggregate fields to adapter-specific types:

```
from elasticsearch.dsl import Keyword
from elasticsearch.dsl import Text as ESText


class ProductSearchModel(
    DatabaseModel,
    part_of=Product,
    database_type="elasticsearch",
    schema_name="catalog_products",
):
    name = Keyword()  # Exact match, no analysis
    description = ESText(analyzer="standard")  # Full-text search
```

### Partial field mapping

A model can map fewer fields than the aggregate. Protean auto-generates the mapping for each field the model leaves out:

```
from elasticsearch.dsl import Text as ESText


class Article(Aggregate):
    title = String(required=True)
    body = Text()
    category = String()


class ArticleSearchModel(DatabaseModel, part_of=Article):
    body = ESText(analyzer="english")  # Override only this field
    # title and category use the default mapping
```

______________________________________________________________________

## Class keywords

The [`DatabaseModel`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#database-model) reference lists each class keyword it accepts. [Multi-database deployment](#multi-database-deployment) covers `database_type`.

```
class ProductReportingModel(
    DatabaseModel,
    part_of=Product,
    schema_name="product_reports",
    database_type="postgresql",
):
    pass
```

______________________________________________________________________

## Multi-database deployment

Register multiple models for the same aggregate, each targeting a different database type:

```
class Customer(Aggregate):
    name = String(required=True)
    email = String()


class CustomerWriteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
    schema_name="customers",
):
    pass


class CustomerSearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="customer_index",
):
    name = Keyword()
```

An aggregate is stored in one provider, set with its `database` option. Its repository uses the model whose `database_type` matches that provider's database type. For example, `Customer` above uses `CustomerSearchModel` on Elasticsearch and `CustomerWriteModel` on PostgreSQL. The aggregate is not written to both.

______________________________________________________________________

## Validation rules

- Model fields **must be a subset** of the aggregate's fields. Defining a field that doesn't exist on the aggregate raises `IncorrectUsageError`.
- A model can have fewer fields than the aggregate (partial mapping).
- A model cannot add fields not present on the aggregate.
- A projection stored in a cache takes no database model. A model for one raises `IncorrectUsageError`. Registration raises when the model names the projection as a class and the projection already has its cache. `domain.init()` raises in every other case.

______________________________________________________________________

See also

- [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md): Provider-specific configuration and field types.
- [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md): Add a database adapter to Protean.
