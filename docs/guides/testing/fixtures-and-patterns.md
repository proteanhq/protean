# Fixtures and Patterns

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Reusable pytest fixtures and `conftest.py` recipes for Protean projects. A
well-organized fixture hierarchy keeps tests focused and fast, and keeps
boilerplate out of them.

## Protean's Pytest Plugin

Protean ships with a pytest plugin that is **automatically activated** when
Protean is installed and needs no configuration. The plugin provides:

- **`--protean-env` CLI option**: Sets `PROTEAN_ENV` before pytest loads
  `conftest.py` (default: `test`), so `domain.toml` environment overlays are
  applied when Domain instances are constructed at import time. The option
  replaces a `PROTEAN_ENV` already set in your shell. Without the option, the
  shell's value applies.
- **Standard markers**: Registers `domain`, `application`, `integration`,
  `slow`, and `bdd` markers so `--strict-markers` accepts them without
  an error.

### `DomainFixture`

Protean also provides `DomainFixture`, a test lifecycle manager. It initializes
the domain, creates and drops the database schema, and activates the domain
context for each test. After each test it clears the data in the database
providers, the brokers and the event store. Caches keep their data.

Import it from `protean.integrations.pytest`:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/conftest.py:import"
```

[`DomainFixture`](../../reference/api/testing.md#domainfixture) has three methods:
`setup()`, `teardown()` and `domain_context()`. The API page describes each one.

!!! warning "`teardown()` drops the tables of the configured database"

    `teardown()` drops the tables of whatever database the test configuration
    names. When `domain.toml` has no `[test]` overlay, the base configuration
    applies, and a test run drops the tables of your development database.
    Point the `[test]` overlay at a database used only for tests.

#### `setup()` warns about a broker that does not answer

`setup()` pings every configured broker once. For each broker that does not
answer, it emits a `UserWarning` that names the broker and its URI, with any
password shown as `***`:

```text
UserWarning: Broker 'default' at redis://127.0.0.1:6379/15 did not answer a
ping. Tests that publish to it will fail, and the per-test reset cannot clear it.
```

When the broker has no URI, or its URI cannot be shown without risking part of
the password, the warning
names the broker's provider instead, as in `Broker 'default' (redis provider)`.

`setup()` still returns, so tests that never touch the broker keep running.
The warning appears once, in pytest's warnings summary. Without it, a suite
whose tests never publish passes with no visible sign of a down broker. When
the per-test reset in `domain_context()` cannot clear the broker, it logs the
failure and continues. pytest shows that log line only for failing tests.

A wrong password or a denied command also makes the ping fail, so check the
broker's credentials as well as its host and port.

To fail the run instead, turn the warning into an error, either on the command
line with `pytest -W error::UserWarning` or in your pytest configuration. Either
form makes every `UserWarning` an error, not only this one:

```toml
--8<-- "guides/testing/fixtures-and-patterns/warnings_as_errors.toml"
```

## The Root `conftest.py`

Every Protean test suite starts with a root `conftest.py` that initializes your
application's domain. This is the single most important file in your test
infrastructure.

### Minimal conftest.py

For projects that use only in-memory adapters (the default), `tests/conftest.py`
looks like this. Here `domain` is your application's domain
(`from myapp import domain`):

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/conftest.py:conftest"
```

The examples on this page use the `User` and `Order` aggregates from that domain:

??? example "The `User` and `Order` aggregates under test"

    ```python
    # fragment
    --8<-- "guides/testing/myapp/models.py:user"
    --8<-- "guides/testing/myapp/models.py:order"
    ```

The session-scoped `app_fixture` initializes the domain **once** for the
entire test run. The per-test `_ctx` fixture activates the domain context
and automatically resets all data (providers, brokers, event store) after
each test. `domain.init()` (called inside `setup()`) registers each element
class in the domain's folder and wires them automatically.

Two tests that each expect an empty store show the reset. Whichever test runs
second fails if the first test's order is still there:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_orders.py:tests"
```

!!!tip "Use `domain.toml` for test configuration"
    Instead of setting `event_processing` and `command_processing` in code,
    you can set both to `"sync"` in a `[test]` overlay. See
    [Add a `[memory]` overlay](#add-a-memory-overlay) for a file with both overlays.
    The pytest plugin sets `PROTEAN_ENV=test` by default, so these overrides
    are applied when the domain is constructed. A `PROTEAN_ENV` already set in
    your shell wins over that default.

### Integration-Ready conftest.py

For projects that test against both in-memory and real infrastructure,
`tests/conftest.py` picks the database from an environment variable. Use this
recipe when you need to switch one adapter at a time. To switch every adapter
at once, use [dual-mode testing](#dual-mode-testing):

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/integration_ready/conftest.py:conftest"
```

`DomainFixture` handles everything: `setup()` calls `domain.init()` and
creates database tables for all configured providers. `teardown()` drops
them. `domain_context()` resets data in providers, brokers, and the event
store after each test.

Switch adapters from the command line:

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:switch_adapters"
```

A test that reads the provider back confirms the switch took effect, so a typo
in `TEST_DB` fails the run instead of quietly falling back to memory:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/integration_ready/test_provider.py:provider_check"
```

Set `REDIS_URL` to run the broker on Redis, and `MESSAGE_DB_URL` to run the event
store on Message DB. Each works alone or together with `TEST_DB`.

`DomainFixture` clears each of them after every test, so point every
URL at a server used only for tests.

## Element classes in tests

An application's tests use `DomainFixture` on the application's domain.
`init()` registers every element class in the domain's folder, so the tests
declare no element classes and register nothing.

A library's tests have no application domain. They declare element classes at
module level, and a fixture builds a domain for each test. The fixture passes
each class to `register()` with no options, calls `init(traverse=False)` and
closes the domain after the test:

```python
--8<-- "guides/testing/fixtures-and-patterns/library/test_library.py:library"
```

A class belongs to one live domain at a time. `domain.close()` releases the
class, so the next test's domain can register it. The fixture calls `close()`
in a `finally` block, so a step that raises still releases the class.

## Common Fixture Patterns

### Per-Test Data Cleanup

`DomainFixture.domain_context()` automatically resets data in all providers,
brokers, and the event store after each test. If you use the recommended
`_ctx` fixture pattern above, **no additional cleanup fixture is needed**.

If you are not using `DomainFixture` and need manual cleanup:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/manual_cleanup/conftest.py:manual_cleanup"
```

Two tests that each expect an empty store show the cleanup works. Whichever
runs second fails if data leaks between tests:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/manual_cleanup/test_cleanup.py:tests"
```

### Repository Helper

Provide quick access to repositories for assertions:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_patterns.py:repository_fixtures"
```

Use them in tests:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_patterns.py:repository_usage"
```

### Shared BDD Steps

Steps that several feature files use go in a `conftest.py`. See
[Shared steps in `conftest.py`](./application-tests.md#shared-steps-in-conftestpy).

### Custom Domain Configuration

Override specific configuration for a subset of tests using a separate
`DomainFixture` in that directory's `conftest.py`:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/custom_config/conftest.py:conftest"
```

This overrides the root-level domain fixture for all tests under
`tests/integration/`. Set `DATABASE_URL` and `REDIS_URL` to servers used only for
tests. `DomainFixture` creates the schema, drops it at
teardown, and cleans up data after each test.

A test in the folder can check the adapters it runs on:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/custom_config/test_provider.py:provider"
```

The override writes to the one `domain.config` that every test shares, and
nothing restores it. In a single `pytest` run, tests outside
`tests/integration/` that run after this fixture also use PostgreSQL and
Redis. Run the integration folder in its own pytest run:

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:integration_folder"
```

### Per-Test Global State Reset

If your domain uses module-level counters or caches, reset them between tests:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_patterns.py:global_state"
```

## Test Organization Patterns

### Flat Layout

For smaller projects, a flat layout works well:

```
tests/
├── conftest.py              # Root fixtures
├── test_book.py             # Aggregate tests
├── test_order.py            # Aggregate + entity tests
├── test_money.py            # Value object tests
└── test_fulfillment.py      # Domain service tests
```

### Layered Layout

For larger projects, organize by testing layer:

```
tests/
├── conftest.py              # Root fixtures (domain setup, cleanup)
├── unit/                    # Domain model tests (always fast)
│   ├── test_book.py
│   ├── test_order.py
│   └── test_money.py
├── bdd/                     # Application tests (in-memory, BDD)
│   ├── conftest.py          # Shared BDD steps
│   ├── registration/
│   │   ├── features/
│   │   │   └── register_user.feature
│   │   ├── conftest.py      # Registration shared steps
│   │   └── test_register_user.py
│   └── ordering/
│       ├── features/
│       │   └── place_order.feature
│       ├── conftest.py      # Ordering shared steps
│       └── test_place_order.py
└── integration/             # Integration tests (real infra, BDD)
    ├── conftest.py          # Real adapter configuration
    ├── features/
    │   ├── order_flow.feature
    │   └── persistence.feature
    ├── test_order_flow.py
    └── test_persistence.py
```

### BDD Directory Conventions

Feature files can be organized by domain concept or by test module. The key is
consistency:

| Pattern | When to Use |
|---------|-------------|
| Feature files next to test modules | Small projects, few scenarios per concept |
| Feature files in `features/` subdirectory | Larger projects, many scenarios |
| Shared steps in parent `conftest.py` | Steps reused across multiple test modules |
| Steps in test module | Steps used only by that module's scenarios |

## Dual-Mode Testing

The `--protean-env` option selects a `domain.toml` environment overlay. The base
configuration names your real adapters. The default `[test]` overlay gives the database,
the event store and the broker a URI used only for tests, because
[`DomainFixture`](#domainfixture) clears all three after each test. A `[memory]` overlay
names the in-memory adapters. The same tests and the same `conftest.py` then run in both
modes:

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:modes"
```

The option applies before pytest loads `conftest.py`, so no folder needs its own
`conftest.py` to switch adapters. The [Dual-Mode Testing](../../patterns/dual-mode-testing.md)
pattern explains which tests work in both modes and when the modes differ.

### Add a `[memory]` overlay

Add a `[memory]` section to your `domain.toml` for each adapter that the base
configuration names. This file has one database, one event store and one broker:

```toml
--8<-- "guides/testing/fixtures-and-patterns/dual_mode/domain.toml"
```

Before the first run on real adapters, create the databases `myapp_test` and
`message_store_test`, and install Message DB in `message_store_test`.

An adapter without a `[memory]` section keeps its real provider. For a second database
named `reporting`, add `[memory.databases.reporting]` with `provider = "memory"`. For a
cache named `default`, add `[memory.caches.default]` with `provider = "memory"`.

If your application has several bounded contexts, add `[memory]` sections to each
domain's `domain.toml`, one for each adapter that domain uses.

### Run the tests in memory

Pass `--protean-env memory` to any pytest command:

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:memory"
```

### Add Makefile targets

Add a target for each command you run often:

```makefile
--8<-- "guides/testing/fixtures-and-patterns/dual_mode/Makefile"
```

### Add a CI fast lane

Add a CI job that runs the tests in memory. The job has no service containers,
so it starts sooner than the job that runs on real adapters:

```yaml
--8<-- "guides/testing/fixtures-and-patterns/dual_mode/ci.yml"
```

Keep the CI job that runs on real adapters. The two jobs run in parallel, and
the real-adapter job finds the problems that only a real adapter has.

## Running Tests Selectively

### By Directory

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:by_directory"
```

### By Gherkin Tag

Gherkin tags become pytest markers, so `-m` selects scenarios. See
[Using tags for selective execution](./application-tests.md#using-tags-for-selective-execution).

### By Keyword

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:by_keyword"
```

### Useful pytest Flags

| Flag | Purpose |
|------|---------|
| `-v` | Verbose output |
| `-x` | Stop on first failure |
| `--tb=short` | Shorter tracebacks |
| `-k "pattern"` | Run tests matching pattern |
| `--lf` | Re-run only last-failed tests |
| `--pdb` | Drop into debugger on failure |

## Coverage Reporting

Name your package as the coverage source in your `pyproject.toml`, and leave out its setup
files:

```toml
--8<-- "guides/testing/fixtures-and-patterns/coverage.toml"
```

Then run your tests with [coverage.py](https://coverage.readthedocs.io/), which
`pytest-cov` also installs. The last command checks the 100% coverage target for your
business logic:

```shell
--8<-- "guides/testing/fixtures-and-patterns/commands.sh:coverage"
```

## Freezing Time

Anything with a deadline, a lock expiry, or a retry backoff is awkward to test
against the real clock. The usual workaround is to sleep just under the
threshold and assert the thing has not happened yet. That workaround is a race:
on a busy CI machine, the code can take longer than the margin you left.

Every domain holds a clock on `domain.clock`. Replace the clock, and any code
reading `domain.clock` sees the time you set. Restore the original clock
afterwards, or the frozen time leaks into every test that runs next:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_patterns.py:frozen_clock"
```

A deadline test then states its intent directly, with nothing to race:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_patterns.py:deadline"
```

The default is `SystemClock`, which returns `datetime.now(UTC)`, so a domain
whose clock you have not replaced behaves exactly as before. `Clock` is a
`Protocol`, so a stub does not subclass anything: a `now()` returning a
timezone-aware UTC `datetime` is the whole contract. Both live
in `protean.utils`.

Prefer replacing `domain.clock` to patching `datetime` at module scope.
A patch replaces `datetime` only in the module you name, and it breaks as soon
as the code moves. By contrast, Protean maintains the clock as a seam, a
supported place where a test can replace the time.

## Anti-Patterns to Avoid

### Don't Mock Domain Objects

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_anti_patterns.py:mock"
```

### Don't Share State Between Tests

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_anti_patterns.py:shared_state"
```

### Don't Test Framework Mechanics

Protean guarantees that fields, value objects, and event dispatch work
correctly. Don't waste tests on behavior the framework already ensures:

```python
# fragment
--8<-- "guides/testing/fixtures-and-patterns/minimal/test_anti_patterns.py:framework"
```
