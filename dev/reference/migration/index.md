# Migration Guides

Guides for upgrading between Protean versions.

- [**v0.19 Migration**](https://docs.proteanhq.com/dev/reference/migration/v0-19/index.md): Protean requires Python 3.12 or newer. Outbox rows of equal priority are claimed in commit order. The `ix_outbox_active` index needs a one-time rebuild. Generated `.proto` files import each other. Generated Avro schemas write `Identifier` fields as plain strings. The email port is removed. A state-based aggregate's events are saved only through `add()`. `ir diff` exits 3 for non-breaking changes and 2 for errors. `upgrade --check` exits 1 for warnings and 2 for errors. A `Dict()` field and a field annotated `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or `dict[str, Any] | list[Any]` accept only JSON content.
- [**v0.18 Migration**](https://docs.proteanhq.com/dev/reference/migration/v0-18/index.md): The web, shell and scaffolder dependencies are now optional install extras. PostgreSQL defaults to psycopg 3. `check` and `verify` write their output in one shared envelope format. The cache API behaves the same way on every adapter. String fields stop sanitizing by default. A subscription owns retry and dead-lettering.
- [**v0.17 Migration**](https://docs.proteanhq.com/dev/reference/migration/v0-17/index.md): The Unit of Work becomes a real transaction. The guide also covers the 1.0 API surface (`event_sourced` option, internalized `is_fact_event`), stream trimming, and the email subsystem deprecation.
- [**v0.16 Migration**](https://docs.proteanhq.com/dev/reference/migration/v0-16/index.md): Outbox column bounds and upgrade steps for v0.16.
- [**v0.15 Migration**](https://docs.proteanhq.com/dev/reference/migration/v0-15/index.md): Breaking changes and upgrade steps for v0.15.
