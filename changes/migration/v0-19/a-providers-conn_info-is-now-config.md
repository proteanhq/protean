---
table: persistence
order: 250
---
**A provider's `conn_info` is now `config`**

Reading `conn_info` on a database raises `AttributeError`.
On Elasticsearch, `database_uri` in `domain.config` keeps the JSON string you configured after `domain.init()`.

---fix---

Read `domain.databases[name].config`.
Parse an Elasticsearch `database_uri` string with `json.loads()` before you read `hosts`.
A custom provider takes `(name, domain, config)` and keeps the table as `config`.
