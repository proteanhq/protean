# Adapter Conformance Testing

Protean provides conformance test suites and tooling to verify that an adapter of any port (database, broker, cache or event store) correctly implements its declared capabilities. This is essential for third-party adapter authors and useful for validating built-in adapters across environments.

## Overview

The conformance tests check that a provider:

- Correctly implements all operations it claims to support
- Handles edge cases consistently (nulls, duplicates, concurrency)
- Works with Protean's Unit of Work, QuerySet, and repository patterns
- Passes the same tests that Protean's built-in adapters pass

The database suite is in `tests/conformance/database/` and covers CRUD, filtering, ordering, transactions, raw queries, schema management, optimistic locking, value objects, associations, and more.

## Port suites under `tests/conformance/`

The Protean repository has one folder per port under `tests/conformance/`: `database`, `broker`, `cache` and `event_store`. The plugin for all four is `tests/conformance/conftest.py`. pytest loads it as the folder's `conftest.py`, so you do not register it.

The `broker` and `cache` folders hold the broker and cache suites. A test that depends on a capability names the `BrokerCapabilities` or `CacheCapabilities` flags it needs, and a test with no flag runs on every adapter. The `event_store` folder holds the event-store suite, described in [The event-store suite](#the-event-store-suite). The `database` folder holds the database suite, described in [The database suite](#the-database-suite). `protean test test-adapter --port <port>` runs the port's folder; see [CLI: `protean test test-adapter`](#cli-protean-test-test-adapter).

[Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md) shows the cache suite run against a worked example adapter. [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md) shows the broker suite run against a worked example adapter.

Each test runs against one adapter. With no options, a test runs against the default adapter of its folder's port: `inline` for `broker`, `memory` for the other three. A plain `pytest tests/conformance` needs no services.

`protean test` runs each suite on its port's default adapter as part of the core run. In an adapter's leg, `-c FULL` and `-c COVERAGE`, it runs a suite on another adapter when an entry in `tests/adapters.toml` lists it in its `conformance` key, as a `"<port>:<adapter>"` pair or as a `{ port, adapter, config }` table. The `redis-cache` entry lists `cache:redis`, the `message-db` entry lists `event_store:message_db`, and the `sqlite` entry lists `event_store:sql` and `database:sqlite`. The `postgresql` entry lists `database:postgresql`, `database:postgresql_psycopg2` and a table that runs `event_store:sql` with a PostgreSQL `database_uri` as `--adapter-config`. `-c EVENTSTORE` runs the event-store suite on Message DB from its own store list. See [Which runs include the conformance suites](https://docs.proteanhq.com/dev/project/contributing/testing/#which-runs-include-the-conformance-suites).

The suites are tests, so the wheel that `pip install protean` fetches does not include them. Run them from a source checkout.

### Options

| Option             | Default                            | Description                                                                                                                                                                                                                                                                                                                                 |
| ------------------ | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--port`           | none                               | One of `database`, `broker`, `cache` or `event_store`. Every test in `tests/conformance/` outside that port's folder is deselected, including the tests that sit directly in `tests/conformance/`.                                                                                                                                          |
| `--adapter`        | `memory`, or `inline` for `broker` | The adapter's registered name, such as `postgresql` or `redis`. On `--port database` it also takes a target, such as `postgresql_psycopg2` or `mariadb`: a name in `tests/conformance/adapter_configs.py` that configures another registered adapter. A name that is neither raises `ConfigurationError`, which lists the registered names. |
| `--adapter-config` | none                               | A JSON object merged over the adapter's built-in configuration, for example `'{"database_uri": "postgresql://localhost/test"}'`. Anything other than a JSON object stops the run with a usage error.                                                                                                                                        |
| `--capability`     | none                               | A flag name, such as `NATIVE_JSON`. pytest keeps only the tests whose `requires` or `requires_any` marker names that flag. A marker that names a composite flag, such as `BASIC_STORAGE` or \`CRUD                                                                                                                                          |

`--port` and `--capability` deselect tests only inside `tests/conformance/`. Tests elsewhere in the same run are kept.

```
# Run the database folder's tests against PostgreSQL
pytest tests/conformance --port database --adapter postgresql

# Point the adapter at another database
pytest tests/conformance --port database --adapter postgresql \
    --adapter-config '{"database_uri": "postgresql://localhost:5432/other"}'

# Run only the tests that need one flag
pytest tests/conformance --port database --adapter postgresql --capability NATIVE_JSON
```

### Fixtures

| Fixture            | Scope             | Description                                                                                |
| ------------------ | ----------------- | ------------------------------------------------------------------------------------------ |
| `adapter_config`   | function          | The adapter's configuration: its built-in row with `--adapter-config` merged over it       |
| `test_domain`      | function, autouse | A `Domain` with the adapter under test as the port's `default` adapter                     |
| `adapter`          | function          | The adapter under test: the domain's default provider, broker or cache, or its event store |
| `run_around_tests` | function, autouse | Resets the adapter's data after each test                                                  |

A test marked `@pytest.mark.no_test_domain` gets no domain, and `test_domain` yields `None`.

### Capability markers

A test names the capability flags it needs with a marker. The flags are the port's capability type: `DatabaseCapabilities`, `BrokerCapabilities`, `CacheCapabilities` or `EventStoreCapabilities`.

- `@pytest.mark.requires(Flag.A, Flag.B)` runs the test only when the adapter declares every flag given.
- `@pytest.mark.requires_any(Flag.A, Flag.B)` runs the test when the adapter declares at least one of them.

```
# fragment
import pytest

from protean.port.database import DatabaseCapabilities


def test_every_adapter_reports_its_capabilities(adapter):
    assert isinstance(adapter.capabilities, DatabaseCapabilities)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_runs_when_the_adapter_declares_crud(adapter):
    assert DatabaseCapabilities.CRUD in adapter.capabilities


@pytest.mark.requires(DatabaseCapabilities.NATIVE_JSON)
def test_runs_only_on_adapters_with_native_json(adapter):
    assert DatabaseCapabilities.NATIVE_JSON in adapter.capabilities


@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
def test_runs_when_the_adapter_declares_either_kind_of_transaction(adapter):
    assert adapter.capabilities & (
        DatabaseCapabilities.TRANSACTIONS | DatabaseCapabilities.SIMULATED_TRANSACTIONS
    )
```

When the adapter lacks a flag, the test is skipped, and the skip reason names the adapter and the flag:

```
SKIPPED [1] test_capability_gates.py:16: memory does not declare NATIVE_JSON
```

For a `requires_any` marker the reason names every flag, joined by `or`. An adapter with no `capabilities` member skips every marked test with the reason `<adapter> declares no capabilities`.

### The event-store suite

The tests in `tests/conformance/event_store/` call only the members of the event-store port, so they run unchanged against any event store. Each module names the `EventStoreCapabilities` flag it needs:

| Module                          | Flag                                                                        | What it checks                                                                              |
| ------------------------------- | --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `test_write.py`                 | `WRITE`                                                                     | Stream and global positions, and what a stored row holds                                    |
| `test_read_stream.py`           | `READ_STREAM`                                                               | Reads of one stream: order, paging by stream position, `limit`                              |
| `test_read_category.py`         | `READ_CATEGORY`                                                             | Exact category match, order and paging by global position, `limit`                          |
| `test_read_all.py`              | `READ_ALL`                                                                  | Reads across every stream in global order                                                   |
| `test_last_message.py`          | `READ_STREAM`, `READ_CATEGORY` or `READ_ALL`                                | The newest row of a stream, a category or the store. Each class names the flag of its read. |
| `test_stream_ids.py`            | `READ_CATEGORY`                                                             | The stream ids of a category, sorted and each listed once                                   |
| `test_snapshot_streams.py`      | `WRITE`                                                                     | The snapshot stream names, sorted and each listed once, with event streams left out         |
| `test_expected_version.py`      | `EXPECTED_VERSION`                                                          | Stale versions raise and write nothing; concurrent writers with one version commit one row  |
| `test_category_commit_order.py` | `CATEGORY_COMMIT_ORDER`                                                     | A category read taken while writers run is a prefix of the final read                       |
| `test_consumer_groups.py`       | `CONSUMER_GROUPS`                                                           | Group members split a category into disjoint sets of streams                                |
| `test_durability.py`            | `DURABLE`                                                                   | Rows written before `close()` are read by a new adapter                                     |
| `test_schema.py`                | `SCHEMA_MANAGEMENT`                                                         | `create_schema()` and `drop_schema()`                                                       |
| `test_lifecycle.py`             | none; the `clear()` tests need `WRITE` and the flags of the reads they call | `capabilities`, `ping()`, `health()`, `get_connection()`, `clear()` and `close()`           |

The memory event store skips the `CONSUMER_GROUPS`, `DURABLE` and `SCHEMA_MANAGEMENT` tests. Message DB skips the `SCHEMA_MANAGEMENT` tests. The SQL event store skips the `CONSUMER_GROUPS` tests. [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) runs this suite against a worked example adapter.

```
# Run the event-store suite against Message DB
pytest tests/conformance --port event_store --adapter message_db
```

## CLI: `protean test test-adapter`

The quickest way to test an adapter is the `test-adapter` CLI command:

```
protean test test-adapter --provider=memory
```

`--port` picks the port whose suite runs: `database` (the default), `broker`, `cache` or `event_store`. The command runs the port's folder under `tests/conformance/` with the plugin described in [Port suites under `tests/conformance/`](#port-suites-under-testsconformance).

The suites are not in the wheel, so run the command from a Protean source checkout. When the suite's folder is missing, the command exits 1, prints the missing folder and says that the conformance suites need a source checkout.

For `broker`, `cache` and `event_store`, the suite clears the adapter's data after every test. The Redis broker and cache run `FLUSHDB`, and the Message DB event store empties its message store. Point `--uri` or `--config` only at a test database that holds nothing else.

### Options

| Option             | Required | Description                                                                                                                                                                                                                                                                                        |
| ------------------ | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--provider`       | Yes      | The adapter's registered name for the port, such as `memory`, `postgresql` or `redis`. On `--port database` it also takes a target, such as `postgresql_psycopg2` or `mariadb`. A name the port's registry does not know exits 1 with the registered names.                                        |
| `--port`           | No       | `database` (the default), `broker`, `cache` or `event_store`. Any other value exits 1 and lists the four ports.                                                                                                                                                                                    |
| `--uri`            | No       | The adapter's connection URI: `database_uri` for `database` and `event_store`, `URI` for `broker` and `cache`. It replaces the same key in `--config`. An adapter with no default URI, such as the Redis broker and cache, needs it, and without it the command exits 1 and names the missing key. |
| `--config`         | No       | A JSON object merged into the adapter configuration, for example `'{"TTL": 60}'`. Anything other than a JSON object exits 1.                                                                                                                                                                       |
| `--capabilities`   | No       | Comma-separated capability flag names of the port, such as `EXPECTED_VERSION` (default: every flag, and the flags the adapter does not declare are reported as SKIP).                                                                                                                              |
| `--verbose` / `-v` | No       | Show detailed test output                                                                                                                                                                                                                                                                          |
| `--test-dir`       | No       | Deprecated. Path to the database conformance suite (default: `tests/conformance/database`). `--port database` only.                                                                                                                                                                                |

### Rows of the report

The command runs pytest once per row of the report. The first row, `unmarked`, runs the tests that need no flag. Then each flag the adapter declares gets a row, in the order the port's capability type defines them. A declared flag runs the tests whose `requires` or `requires_any` marker names it. Each flag the adapter does not declare gets a `SKIP (not declared)` row after all the run rows, and the command does not run pytest for it.

With `--capabilities`, the report has only the rows of the named flags and no `unmarked` row. A named set of the port's capability type, such as `BASIC` for `event_store`, stands for each flag in it.

On `--port database`, `--capabilities` still takes the old marker names, such as `basic_storage`, until 0.21.0. Each one raises `RemovedInProtean021Warning` and runs the rows of the flags it stood for. An unknown name exits 1 with the valid names, and an empty name, as in `basic_storage,,`, exits 1.

On `--port database`, the configuration starts from the provider's row in `tests/conformance/adapter_configs.py`. `--config` and `--uri` replace keys in that row.

On every port, a row with no test, such as a declared flag no test names yet, is reported as `SKIP (no tests collected)`. A row where pytest skipped every test it ran is reported as `SKIP (all N tests skipped)`, where N is the number of skipped tests. A row that also has a passed, failed, xfailed or xpassed test is reported as PASS or FAIL from the pytest exit code.

The command exits 1 when any row fails, or when no row collects a test. A failed row with no pytest summary, such as a pytest usage error, shows the last line pytest wrote.

### Examples

```
# Test the memory provider (no external services needed)
protean test test-adapter --provider=memory

# Test PostgreSQL with a specific connection URI
protean test test-adapter --provider=postgresql \
    --uri="postgresql://postgres:postgres@localhost:5432/testdb"

# Test only specific capabilities
protean test test-adapter --provider=memory \
    --capabilities=CRUD,SIMULATED_TRANSACTIONS

# Test the memory event store
protean test test-adapter --port=event_store --provider=memory

# Test the Message DB event store against a test-only database
protean test test-adapter --port=event_store --provider=message_db \
    --uri="postgresql://message_store@localhost:5433/message_store"

# Test the Redis broker against a test-only Redis database
protean test test-adapter --port=broker --provider=redis \
    --uri="redis://localhost:6379/15"

# Verbose output for debugging failures
protean test test-adapter --provider=postgresql \
    --uri="postgresql://localhost/test" -v
```

### Sample Output

```
Running database conformance tests for adapter 'memory' (MemoryDatabase)...
Capabilities to test: unmarked, CRUD, FILTER, BULK_OPERATIONS, ORDERING, SIMULATED_TRANSACTIONS, OPTIMISTIC_LOCKING, RAW_QUERIES, BOUNDED_DELETE, INSERT_IF_ABSENT
Capabilities to skip: TRANSACTIONS, SCHEMA_MANAGEMENT, CONNECTION_POOLING, SCHEMA_MIGRATIONS, NATIVE_JSON, NATIVE_ARRAY, NATIVE_CLAIM, FILTERED_CLAIM_CANDIDATES


Conformance Report: memory
==========================

Capability               Status     Tests
--------------------------------------------------------
unmarked                 PASS       15/15
CRUD                     PASS       282/282
FILTER                   PASS       152/152
BULK_OPERATIONS          PASS       21/21
ORDERING                 PASS       27/27
SIMULATED_TRANSACTIONS   PASS       65/65
OPTIMISTIC_LOCKING       PASS       34/34
RAW_QUERIES              PASS       2/2
BOUNDED_DELETE           PASS       1/1
INSERT_IF_ABSENT         PASS       2/2
TRANSACTIONS             SKIP       (not declared)
SCHEMA_MANAGEMENT        SKIP       (not declared)
CONNECTION_POOLING       SKIP       (not declared)
SCHEMA_MIGRATIONS        SKIP       (not declared)
NATIVE_JSON              SKIP       (not declared)
NATIVE_ARRAY             SKIP       (not declared)
NATIVE_CLAIM             SKIP       (not declared)
FILTERED_CLAIM_CANDIDATES SKIP       (not declared)
--------------------------------------------------------
Total: 601 passed, 0 failed, 0 errors, 8 capabilities skipped
```

A test that names two flags runs in both rows, so the row counts add up to more than the number of tests. The counts change as tests join the suite.

For the memory cache, the rows are `unmarked` and then the `CacheCapabilities` flags. Every cache test names a flag, so the `unmarked` row collects no test:

```
Conformance Report: memory
==========================

Capability               Status     Tests
--------------------------------------------------------
unmarked                 SKIP       (no tests collected)
KEY_VALUE                PASS       55/55
TTL                      PASS       15/15
PATTERN_MATCH            PASS       20/20
SHARED                   SKIP       (not declared)
DURABLE                  SKIP       (not declared)
--------------------------------------------------------
Total: 90 passed, 0 failed, 0 errors, 2 capabilities skipped
```

## Pytest Plugin

Deprecated since 0.19.0, removed in 0.21.0

`protean.integrations.pytest.adapter_conformance` raises `RemovedInProtean021Warning` when it is imported. It keeps working until 0.21.0. Run `protean test test-adapter --provider <name>` from a source checkout instead. The database suite is in `tests/conformance/database/`. See [The database suite](#the-database-suite).

For more control, use the conformance testing pytest plugin directly in your test suite.

### Loading the Plugin

The conformance plugin is **not auto-registered**. Load it explicitly in your `conftest.py`:

```
# fragment
pytest_plugins = ["protean.integrations.pytest.adapter_conformance"]
```

Tests under that `conftest.py` then receive a `test_domain` configured with the adapter under test, `memory` unless you pass `--db`:

```
# fragment
def test_the_default_adapter_under_test_is_memory(test_domain, db_config):
    assert db_config["provider"] == "memory"
    assert test_domain.databases["default"].config["provider"] == "memory"
```

### CLI Options

The plugin registers these pytest CLI options:

| Option          | Default  | Description                                                                                            |
| --------------- | -------- | ------------------------------------------------------------------------------------------------------ |
| `--db`          | `MEMORY` | Built-in provider key (`MEMORY`, `POSTGRESQL`, `SQLITE`, `ELASTICSEARCH`, `MSSQL`, `MYSQL`, `MARIADB`) |
| `--db-provider` | —        | Provider name for custom/external adapters (e.g. `dynamodb`)                                           |
| `--db-uri`      | —        | Database connection URI for custom adapters                                                            |
| `--db-extra`    | —        | JSON string of extra provider config (e.g. `'{"pool_size": 5}'`)                                       |

### Fixtures

The plugin provides these fixtures:

| Fixture            | Scope             | Description                                             |
| ------------------ | ----------------- | ------------------------------------------------------- |
| `db_config`        | session           | Resolves provider configuration from CLI options        |
| `store_config`     | session           | Default event store config (memory)                     |
| `broker_config`    | session           | Default broker config (inline)                          |
| `test_domain`      | function, autouse | Creates a Domain configured with the adapter under test |
| `db`               | function          | Creates/drops database artifacts around each test       |
| `run_around_tests` | function, autouse | Resets data after each test                             |

### Auto-Skip Behavior

Tests are automatically skipped when the provider lacks a required capability. No manual skip markers or conditionals are needed:

```
SKIPPED [1] Provider 'elasticsearch' (ESDatabase) lacks
required capability: raw_queries
```

### Overriding `db_config`

External adapter packages can override the `db_config` fixture for full control:

```
# fragment
# tests/conftest.py
import pytest

pytest_plugins = ["protean.integrations.pytest.adapter_conformance"]

@pytest.fixture(scope="session")
def db_config():
    return {
        "provider": "dynamodb",
        "database_uri": "http://localhost:8000",
        "region": "us-east-1",
    }
```

## The database suite

The tests in `tests/conformance/database/` run against any database adapter. A test that needs `DatabaseCapabilities` flags names them with the `requires` or `requires_any` marker. The main modules:

| Module                          | Flags its tests require                                                                                                                                                                                                                                                                                             | What it tests                                                                                         |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `test_crud.py`                  | `CRUD`, `FILTER`                                                                                                                                                                                                                                                                                                    | Create, read, update, delete single records                                                           |
| `test_filtering.py`             | `CRUD`, `FILTER`, `ORDERING`; `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` for `F()`                                                                                                                                                                                                                                  | Filtering, lookups (incl. `isnull`, `lt`/`lte`), and `F()` column comparison                          |
| `test_queryset.py`              | `CRUD`, `FILTER`, `ORDERING`                                                                                                                                                                                                                                                                                        | QuerySet chaining, pagination, `count()`, `only()` projection                                         |
| `test_ordering.py`              | `CRUD`, `FILTER`, `ORDERING`; `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` for null ordering                                                                                                                                                                                                                          | Server-side result ordering                                                                           |
| `test_bulk_operations.py`       | `CRUD`, `FILTER`, `BULK_OPERATIONS`, `ORDERING`, `BOUNDED_DELETE`; `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` for `update_all()` in a Unit of Work                                                                                                                                                                  | `update_all()`, `delete_all()`, `delete_top()`                                                        |
| `test_claim.py`                 | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`; `CRUD` for every test class; `FILTER` for the core claim tests; `TRANSACTIONS` for no-double-claim; `FILTERED_CLAIM_CANDIDATES` for paged hold-back reads; `NATIVE_CLAIM` for the dispatch to the DAO; `TRANSACTIONS` and `NATIVE_CLAIM` for hold-back under contention | `claim()` find-and-claim correctness and no-double-claim                                              |
| `test_persistence.py`           | `CRUD`; `FILTER` for persistence through a repository; `OPTIMISTIC_LOCKING` for concurrent updates                                                                                                                                                                                                                  | End-to-end aggregate persistence                                                                      |
| `test_stored_names.py`          | `CRUD`, `FILTER`; `ORDERING` for the renamed field, claim and renamed identifier tests                                                                                                                                                                                                                              | Queries, sorts, writes and claims on renamed fields, links and value object paths                     |
| `test_value_objects.py`         | `CRUD`                                                                                                                                                                                                                                                                                                              | Value object embedding and retrieval                                                                  |
| `test_associations.py`          | `CRUD`                                                                                                                                                                                                                                                                                                              | Single children, child lists and links to a parent                                                    |
| `test_complex_fields.py`        | `CRUD`                                                                                                                                                                                                                                                                                                              | `list`, `dict` and nested field types                                                                 |
| `test_optimistic_locking.py`    | `CRUD`, `OPTIMISTIC_LOCKING`                                                                                                                                                                                                                                                                                        | Version-based concurrency control                                                                     |
| `test_provider.py`              | `CRUD`, `FILTER`                                                                                                                                                                                                                                                                                                    | Provider health checks and data reset                                                                 |
| `test_provider_lifecycle.py`    | `CRUD`, `FILTER`                                                                                                                                                                                                                                                                                                    | Provider init, close, ping                                                                            |
| `test_transactions.py`          | `CRUD`; `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`; `SIMULATED_TRANSACTIONS` for a read outside the Unit of Work                                                                                                                                                                                                    | Unit of Work commit/rollback                                                                          |
| `test_atomic_transactions.py`   | `CRUD`, `TRANSACTIONS`                                                                                                                                                                                                                                                                                              | ACID transaction guarantees                                                                           |
| `test_read_your_writes.py`      | `CRUD`, `TRANSACTIONS`; `FILTER` for reads inside a Unit of Work                                                                                                                                                                                                                                                    | Reads inside a Unit of Work see its pending writes; a rollback leaves no partial write                |
| `test_raw_queries.py`           | `CRUD`, `RAW_QUERIES` for raw query execution; none for the `NotSupportedError` test, which runs only on an adapter without `RAW_QUERIES`                                                                                                                                                                           | Raw query execution, and the error an adapter without raw queries raises                              |
| `test_schema_management.py`     | `SCHEMA_MANAGEMENT`; `CRUD` for every test except the drop tests                                                                                                                                                                                                                                                    | Create/drop database artifacts                                                                        |
| `test_native_json.py`           | `CRUD`, `NATIVE_JSON`                                                                                                                                                                                                                                                                                               | Native JSON column support                                                                            |
| `test_native_array.py`          | `CRUD`, `NATIVE_ARRAY`                                                                                                                                                                                                                                                                                              | Native array column support                                                                           |
| `test_declared_capabilities.py` | none                                                                                                                                                                                                                                                                                                                | A built-in adapter declares the flags its row in `tests/adapters/database/test_capabilities.py` lists |

`test_declared_capabilities.py` skips a provider that does not ship with Protean.

```
# Run the database suite against the psycopg2 driver
pytest tests/conformance --port database --adapter postgresql_psycopg2
```

### Query API primitive coverage

Each query and persistence-path primitive's tests require capability flags. An adapter that declares those flags must pass the tests. See [ADR-0023](https://docs.proteanhq.com/dev/adr/0023-query-api-conformance-contract-and-capability-tiers/index.md) for the rationale.

| Primitive                            | Required flags                                  | Adapters that must pass       |
| ------------------------------------ | ----------------------------------------------- | ----------------------------- |
| `count()`                            | `CRUD`, `FILTER`                                | all (including Elasticsearch) |
| `only()` projection                  | `CRUD`, `FILTER`, `ORDERING`                    | all                           |
| `isnull` lookup                      | `CRUD`, `FILTER`                                | all                           |
| `lt` / `lte` lookups                 | `CRUD`, `FILTER`                                | all                           |
| `delete_top` bounded delete          | `CRUD`, `FILTER`, `BULK_OPERATIONS`, `ORDERING` | all                           |
| `F()` column comparison              | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`      | in-memory + SQL               |
| `claim` correctness                  | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`      | in-memory + SQL               |
| `claim` no-double-claim (concurrent) | `TRANSACTIONS`                                  | SQL only                      |

`F()` and `claim` need a transaction flag because Elasticsearch does not support them: it raises `NotImplementedError` for `F`-bearing predicates, and its document-versioning makes it unsuitable as a concurrent claim store. Elasticsearch declares no transaction flag, so it skips them.

## For External Adapter Authors

Follow these steps to validate your custom adapter:

### 1. Install Protean from source

The conformance suites are tests in the Protean repository, so the wheel that `pip install protean` fetches does not include them. Install from a source checkout:

```
git clone https://github.com/proteanhq/protean.git
pip install -e ./protean
```

### 2. Register your adapter

Install your adapter's package in the same environment. Its `register()` function adds the provider to `protean.infra.registry.databases`, as [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/#register-it-with-an-entry-point) shows.

### 3. Run the conformance suite

From the root of the source checkout:

```
protean test test-adapter --port database --provider your-provider-name \
    --uri "your://connection-string"
```

Or run pytest on the suite directly:

```
pytest tests/conformance --port database --adapter your-provider-name \
    --adapter-config '{"database_uri": "your://connection-string"}'
```

Without `--port database --adapter <name>`, pytest runs the suite against the in-memory database.

### 4. Read the report

Review which capabilities pass and which fail. Fix failures in your adapter implementation and re-run until all declared capabilities pass. `test_declared_capabilities.py` checks only the providers that ship with Protean, and it skips your adapter.

## Custom Field Conformance

The same idea applies to a field over a [custom Python type](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md). Protean ships a reusable check that you run against a field declared with `field(converter=..., serializer=...)`, so you can prove your field before you depend on it.

```
# fragment
from protean.integrations.pytest.custom_field_conformance import (
    run_custom_field_conformance,
)
```

`run_custom_field_conformance(annotation, field, *, valid_input, expected, invalid_input)` takes these arguments:

- `annotation`: The field's annotation, such as `Color` or `Color | None`.
- `field`: The `field(...)` call.
- `valid_input`: A raw value that should parse.
- `expected`: The value that `valid_input` should parse to. The check compares with `==`, so the custom type needs a meaningful `__eq__`.
- `invalid_input`: A raw value that the field should reject.

The function builds its own in-memory domain and declares `sample: annotation = field` on a throwaway aggregate. It then asserts the custom-field contract:

- **Cast**: The converter parses `valid_input` into `expected`, and the field rejects `invalid_input` with a `ValidationError`.
- **Default**: A field that is not required accepts its own default.
- **Round trip**: The value equals `expected` after a save and a reload, and after a replay of the aggregate's fact event.

Call it inside a test:

```
# fragment
from protean.fields import field


def test_color_field_conformance():
    run_custom_field_conformance(
        Color,
        field(converter=parse_color, serializer=color_to_hex),
        valid_input="#3366ff",
        expected=Color("#3366FF"),
        invalid_input="not-a-color",
    )
```

The `Color` type, its converter and its serializer

```
# fragment
import re


class Color:
    """An RGB color stored as a ``#RRGGBB`` hex string."""

    __slots__ = ("hex",)

    def __init__(self, value: str) -> None:
        normalized = str(value).upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", normalized):
            raise ValueError(f"{value!r} is not a '#RRGGBB' hex color")
        self.hex = normalized

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Color) and other.hex == self.hex

    def __hash__(self) -> int:
        return hash(self.hex)

    def __repr__(self) -> str:
        return f"Color({self.hex!r})"


def parse_color(value: object) -> Color:
    """Parse a raw value into a Color, accepting an existing Color unchanged."""
    if isinstance(value, Color):
        return value
    return Color(value)  # type: ignore[arg-type]


def color_to_hex(color: Color) -> str:
    return color.hex
```

For a [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) that sets both options, pass the shared type and an empty `field()`:

```
# fragment
type Coupon = Annotated[
    CouponCode, field(converter=parse_coupon, serializer=format_coupon)
]

run_custom_field_conformance(
    Coupon,
    field(),
    valid_input="SPRING-10",
    expected=CouponCode("SPRING", 10),
    invalid_input="SPRING",
)
```

The function raises these errors:

| Error                 | Cause                                                                                                          |
| --------------------- | -------------------------------------------------------------------------------------------------------------- |
| `AssertionError`      | The field breaks the contract. An example is a serializer whose output the converter turns into another value. |
| `TypeError`           | The second argument is not a `field()` call, or the field sets no `converter` and `serializer`.                |
| `IncorrectUsageError` | Protean refuses the declaration, such as a custom class with no `converter`.                                   |

A converter refuses a value by raising `ValueError`, `AssertionError` or Protean's `ValidationError`. On a field with a bound, such as `min_value`, the serializer runs while the field validates the value. The same three errors from that serializer refuse the value too. The function raises `AssertionError` when the field refuses `valid_input`.

Once the aggregate class is built, the function turns two more errors into an `AssertionError`:

- An `IncorrectUsageError` from the converter or the serializer.
- A `ValidationError` from the serializer of a field with no bound.

Any other error from the converter or the serializer passes through unchanged. Examples are the `AttributeError` that `value.split(",")` raises for a number, and a `ValueError` from the serializer of a field with no bound.

## Related pages

- Learn about [database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities)
- Write a [database adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md)
- Understand the [pytest plugin](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md) for application testing
