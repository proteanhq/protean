---
table: adapter-authors
order: 190
---
**`BaseLookup` is now `LookupPort`**

Importing `protean.port.dao.BaseLookup` fails.
`get_lookup()` raises `NotImplementedError` naming the lookup and the provider when the registered class does not have `LookupPort` in its MRO.

---fix---

Subclass `LookupPort`.
Set `source`, `target` and `database_model_cls` in your base class constructor, and define `process_source()` and `process_target()` if you call them.
A subclass of the SQL or Elasticsearch `DefaultLookup` needs no change.
