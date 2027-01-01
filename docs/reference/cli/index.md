# CLI

When you install Protean, you also get the `protean` script, a command line interface, in your virtualenv. Driven by [Typer](https://typer.tiangolo.com), the script gives access to commands that can help you scaffold projects, generate new code, and run background servers. The `--help` option will give more information about any commands and options.

Some commands need an extra. `protean[cli]` installs the `shell`, `scaffold` and `mcp`
extras, and `protean[all]` installs `server` and `cli`.

Most commands accept a domain instance. They load and initialize the
domain so that it is ready for shell access. The
[`--domain`](project/discovery.md) option is used to specify how to load the
domain.

`check` and `verify` emit one shared
[result envelope and exit-code convention](conventions.md), so a script or an
agent can consume them uniformly. Protean is moving its other JSON-printing
commands onto the same envelope. The conventions page lists which commands
follow the standard today.

| Command                        |                                    |
| :----------------------------- | :----------------------------------|
| [`protean check`](check.md)            | Validate a domain and report architecture fitness diagnostics |
| [`protean verify`](verify.md)          | Init + check + tests in one command, with one verdict |
| [`protean new`](project/new.md)        | Creating a domain                  |
| [`protean shell`](project/shell.md)    | Working with the shell             |
| [`protean server`](runtime/server.md)  | Running an async background server |
| [`protean observatory`](runtime/observatory.md) | Running the observability dashboard |
| [`protean mcp`](runtime/mcp.md)         | Running the MCP server for a coding agent |
| [`protean dx install`](project/dx.md)   | Write a project's agent-facing files (AGENTS.md, the CLAUDE.md bridge, `.mcp.json`, and the per-editor files) |
| [`protean ir show`](ir.md)                   | Display the domain's IR as JSON or summary |
| [`protean db setup`](data/database.md)       | Create all database tables         |
| [`protean db drop`](data/database.md)        | Drop the domain's tables           |
| [`protean db truncate`](data/database.md)    | Delete all data, preserve schema   |
| [`protean db init`](data/database.md)        | Create a migrations folder         |
| [`protean db migrate`](data/database.md)     | Write a migration for model changes |
| [`protean db upgrade`](data/database.md)     | Apply migrations to the database   |
| [`protean db downgrade`](data/database.md)   | Revert migrations in the database  |
| [`protean db check`](data/database.md)       | Report tables that differ from the table definitions |
| [`protean snapshot create`](data/snapshot.md)| Create snapshots for ES aggregates |
| [`protean projection rebuild`](data/projection.md) | Rebuild projections from events |
| [`protean events read`](data/events.md)     | Read and display events from a stream |
| [`protean events stats`](data/events.md)    | Show stream statistics across the domain |
| [`protean events search`](data/events.md)   | Search for events by type |
| [`protean events history`](data/events.md)  | Display aggregate event timeline |
| [`protean dlq list`](data/dlq.md)           | List failed DLQ messages |
| [`protean dlq inspect`](data/dlq.md)        | Inspect a specific DLQ message |
| [`protean dlq replay`](data/dlq.md)         | Replay a DLQ message to its original stream |
| [`protean dlq replay-all`](data/dlq.md)     | Replay all DLQ messages for a subscription |
| [`protean dlq purge`](data/dlq.md)          | Purge DLQ messages for a subscription |
| [`protean schema generate`](schema.md)      | Generate JSON Schema files for all data-carrying elements |
| [`protean schema show`](schema.md)          | Display the JSON Schema for a specific element |

!!! note

    **Developing Protean:** These commands are for contributors working on
    Protean itself, not for end-user application projects. `protean test` and
    `protean test test-adapter` drive the framework's own pytest suite and
    hardcode framework-repo paths; their `--help` output is labelled
    `[Framework development]`.

    | Command                        |                                    |
    | :----------------------------- | :----------------------------------|
    | [`protean docs`](project/docs.md)      | Documentation helpers              |
    | [`protean test`](../../project/contributing/testing.md) | Framework test runner |
    | [`protean test test-adapter`](../../project/contributing/testing.md) | Adapter conformance runner for every port |
