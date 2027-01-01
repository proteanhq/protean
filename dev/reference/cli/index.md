# CLI

When you install Protean, you also get the `protean` script, a command line interface, in your virtualenv. Driven by [Typer](https://typer.tiangolo.com), the script gives access to commands that can help you scaffold projects, generate new code, and run background servers. The `--help` option will give more information about any commands and options.

Some commands need an extra. `protean[cli]` installs the `shell`, `scaffold` and `mcp` extras, and `protean[all]` installs `server` and `cli`.

Most commands accept a domain instance. They load and initialize the domain so that it is ready for shell access. The [`--domain`](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) option is used to specify how to load the domain.

`check` and `verify` emit one shared [result envelope and exit-code convention](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md), so a script or an agent can consume them uniformly. Protean is moving its other JSON-printing commands onto the same envelope. The conventions page lists which commands follow the standard today.

| Command                                                                                               |                                                                                                               |
| ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md)                        | Validate a domain and report architecture fitness diagnostics                                                 |
| [`protean verify`](https://docs.proteanhq.com/dev/reference/cli/verify/index.md)                      | Init + check + tests in one command, with one verdict                                                         |
| [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md)                    | Creating a domain                                                                                             |
| [`protean shell`](https://docs.proteanhq.com/dev/reference/cli/project/shell/index.md)                | Working with the shell                                                                                        |
| [`protean server`](https://docs.proteanhq.com/dev/reference/cli/runtime/server/index.md)              | Running an async background server                                                                            |
| [`protean observatory`](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md)    | Running the observability dashboard                                                                           |
| [`protean mcp`](https://docs.proteanhq.com/dev/reference/cli/runtime/mcp/index.md)                    | Running the MCP server for a coding agent                                                                     |
| [`protean dx install`](https://docs.proteanhq.com/dev/reference/cli/project/dx/index.md)              | Write a project's agent-facing files (AGENTS.md, the CLAUDE.md bridge, `.mcp.json`, and the per-editor files) |
| [`protean ir show`](https://docs.proteanhq.com/dev/reference/cli/ir/index.md)                         | Display the domain's IR as JSON or summary                                                                    |
| [`protean db setup`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)             | Create all database tables                                                                                    |
| [`protean db drop`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)              | Drop the domain's tables                                                                                      |
| [`protean db truncate`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)          | Delete all data, preserve schema                                                                              |
| [`protean db init`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)              | Create a migrations folder                                                                                    |
| [`protean db migrate`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)           | Write a migration for model changes                                                                           |
| [`protean db upgrade`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)           | Apply migrations to the database                                                                              |
| [`protean db downgrade`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)         | Revert migrations in the database                                                                             |
| [`protean db check`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)             | Report tables that differ from the table definitions                                                          |
| [`protean snapshot create`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md)      | Create snapshots for ES aggregates                                                                            |
| [`protean projection rebuild`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) | Rebuild projections from events                                                                               |
| [`protean events read`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)            | Read and display events from a stream                                                                         |
| [`protean events stats`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)           | Show stream statistics across the domain                                                                      |
| [`protean events search`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)          | Search for events by type                                                                                     |
| [`protean events history`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)         | Display aggregate event timeline                                                                              |
| [`protean dlq list`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)                  | List failed DLQ messages                                                                                      |
| [`protean dlq inspect`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)               | Inspect a specific DLQ message                                                                                |
| [`protean dlq replay`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)                | Replay a DLQ message to its original stream                                                                   |
| [`protean dlq replay-all`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)            | Replay all DLQ messages for a subscription                                                                    |
| [`protean dlq purge`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md)                 | Purge DLQ messages for a subscription                                                                         |
| [`protean schema generate`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md)             | Generate JSON Schema files for all data-carrying elements                                                     |
| [`protean schema show`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md)                 | Display the JSON Schema for a specific element                                                                |

Note

**Developing Protean:** These commands are for contributors working on Protean itself, not for end-user application projects. `protean test` and `protean test test-adapter` drive the framework's own pytest suite and hardcode framework-repo paths; their `--help` output is labelled `[Framework development]`.

| Command                                                                                             |                                           |
| --------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| [`protean docs`](https://docs.proteanhq.com/dev/reference/cli/project/docs/index.md)                | Documentation helpers                     |
| [`protean test`](https://docs.proteanhq.com/dev/project/contributing/testing/index.md)              | Framework test runner                     |
| [`protean test test-adapter`](https://docs.proteanhq.com/dev/project/contributing/testing/index.md) | Adapter conformance runner for every port |
