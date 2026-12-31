---
table: persistence
order: 30
---
**A range filter or a sort on a `Decimal` field raises on Elasticsearch**

`gt`, `gte`, `lt`, `lte`, `order_by()` and `delete_top()` on a `Decimal` field raise `IncorrectUsageError`.
A projection that names the field in its `order_by` option raises it when a read loads records and on the save of a new record.
A rebuild then deletes the projection's records and skips those events.

---fix---

Map the field to `Double()` in a [custom model](../../reference/adapters/database/elasticsearch.md#custom-elasticsearch-model), which compares about 16 significant digits.
Then [recreate the index and reindex](#reindex-an-elasticsearch-index).
For a projection, do both before a rebuild, or remove the field from `order_by`.
When the model renames the field, as `amount = "price_net"` does, subclass `ElasticsearchModel` to add `price_net = Double()`.
[Field Mapping](../../reference/adapters/database/elasticsearch.md#field-mapping) lists the calls that raise.
