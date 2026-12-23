# Write an Adapter

A contributor adds an adapter to Protean in Protean's own repository. The conformance suites these guides run live there too, under `tests/conformance/event_store/`, `tests/conformance/cache/`, `tests/conformance/broker/` and `tests/conformance/database/`.

Each guide registers the adapter class with Protean's adapter registry under a provider name. When Protean loads a registered class that leaves an abstract method or property of its Port unimplemented, the registry raises `ConfigurationError` and names each missing member. An installed package's entry point replaces a class registered earlier under the same name, and Protean logs a warning when it does.

- [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md): implement `EventStorePort` for a new event store.
- [Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md): implement `CachePort` for a new cache.
- [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md): implement `BrokerPort` for a new broker.
- [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md): implement the database Ports for a new database.

## Register an adapter

Each guide shows the `register()` function and the entry point for its Port. These steps are the same for every Port.

After you edit `pyproject.toml`, run `uv sync --all-extras --all-groups`. The installed package then lists the new entry point.

The example module in each guide also calls `register()` when it is imported, so a test run can load it as a pytest plugin. Leave that call out of your adapter.

When the adapter needs an optional extra, such as a client library, put `register()` in the Port's `__init__.py`, such as `src/protean/adapters/cache/__init__.py`, and point the entry point at it. The registry stores the class's dotted path, so registering the name does not import the client library. Without the extra, looking up the name then fails on the missing module instead of reporting an unknown name.

## Run the conformance suite

Each Port has a conformance suite that checks an adapter against the Port and against each flag the adapter declares. Run it from a source checkout of Protean. The wheel that `pip install protean` fetches does not include the `tests/` folder.

Each guide gives the `protean test test-adapter` command for its Port. In that command, `<name>` is the name `register()` uses. The command prints a row for the tests that need no flag and a row for each flag the adapter declares. Each flag the adapter does not declare shows as `SKIP (not declared)`. When the adapter needs a connection URI or other settings, pass `--uri` or `--config`.

The command finds the adapter through its entry point, so the adapter must be installed. The example in each guide is not installed, so its test run puts the example's folder on `PYTHONPATH` and loads the module as a pytest plugin.

[Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/#cli-protean-test-test-adapter) lists every option of the command.
