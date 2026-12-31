---
table: cli
order: 80
---
**`protean new` drops the `migrate` target and lists empty folders**

A project that `protean new` generates has no `migrate` Makefile target, so `make migrate` stops with "No rule to make target".
The `--dry-run` list and the `create_project` return value include empty folders with a trailing `/`.

---fix---

Run `make db-migrate m="message"` and `make db-upgrade` on a SQL project ([Schema migrations](../../reference/cli/project/new.md#schema-migrations)).
Skip or handle list entries that end in `/`.
