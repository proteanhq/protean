# Integration Tests

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Integration tests verify that your application works correctly with real
infrastructure, databases, message brokers, event stores, and caches. They
exercise the same code paths as production, giving you confidence that your
domain logic persists and communicates correctly through real adapters.

Like [application tests](./application-tests.md), we recommend using
**pytest-bdd** for integration tests. The BDD structure works just as well
here. The only difference is the domain is configured with real infrastructure
instead of in-memory adapters.

Integration tests are written the same way as
[application tests](./application-tests.md), with feature files and step
definitions, but they swap in real adapters (PostgreSQL, Redis, etc.) via
configuration overrides. Use pytest markers to
keep them separate from your fast in-memory suite.

## Configuring for Real Infrastructure

The key difference from application tests is the domain configuration. Override
your database, broker, or event store settings in
`tests/integration/conftest.py` and use `DomainFixture` to manage the lifecycle.
[Custom domain configuration](./fixtures-and-patterns.md#custom-domain-configuration)
has the `conftest.py`. The override changes the one `domain.config` that every
test shares, so run the integration folder in its own pytest run, as the
commands in [Separating integration tests](#separating-integration-tests) show.

The feature files below start with a step that the same `conftest.py` defines:

```python
# fragment
--8<-- "guides/testing/integration-tests/integration/conftest.py:domain_step"
```

## Using Server Test Mode

For integration tests that exercise async message flows (event handlers,
projectors, process managers), use the server's **test mode**. It processes
all available messages and cascading events, then exits.

The examples in this section test the domain below. Placing an order raises
`OrderPlaced`. An event handler reserves stock and raises `InventoryReserved`,
and a second handler marks the order shipped. The fixtures set both processing
modes to `"async"`, so these handlers run only when the engine runs:

??? example "The domain and fixtures under test"

    ```python
    # fragment
    --8<-- "guides/testing/integration-tests/fulfillment/__init__.py:domain"
    ```

    ```python
    # fragment
    --8<-- "guides/testing/integration-tests/conftest.py:conftest"
    ```

    The tests read an order back with a small helper in the test module:

    ```python
    # fragment
    --8<-- "guides/testing/integration-tests/001/domain.py:get_order"
    ```

```python
# fragment
--8<-- "guides/testing/integration-tests/001/domain.py:engine_test_mode"
```

Test mode handles cascading events automatically. If processing one event
raises another, the engine continues until all chains are complete:

```python
# fragment
--8<-- "guides/testing/integration-tests/001/domain.py:cascade"
```

You can also invoke test mode from the CLI:

```bash
protean server --domain=my_domain --test-mode
```

See [Run the Server](../server/index.md#test-mode) for CLI details.

## Driving flows with `process_and_wait`

The `Engine(domain, test_mode=True).run()` calls above are the low-level
primitive. For most tests, `protean.testing` provides higher-level helpers.
With these helpers, the **same test body works in both synchronous and
asynchronous processing modes**. The helpers also hand you the events and
errors, so you do not read outbox rows or event-store streams yourself.

`process_and_wait(command, domain)` processes a command through its full runtime
path (`handler → aggregate → UoW commit → outbox → engine → subscription →
projector`) and waits for the effects to settle. In sync mode the chain runs
inline; in async mode it drains a bounded test-mode engine before returning. It
returns a `ProcessResult`:

```python
# fragment
--8<-- "guides/testing/integration-tests/001/domain.py:process_and_wait"
```

A `ProcessResult` exposes exactly what an integration test asserts on:

- `result`: The handler's return value (sync) or the enqueued command's store position (async).
- `events`: An `EventLog` of every event raised in the command's correlation chain.
- `error` / `succeeded` / `failed`: the synchronous or submission-time error (an unregistered command, an expired deadline, a duplicate key, an enrichment `ValidationError`). Asynchronous *handler* failures happen after the command is enqueued, are absorbed by the engine (retries or DLQ), and are not surfaced here.

### Asserting on events with `EventLog`

`outcome.events` is an `EventLog` with Pythonic access by type or index:

```python
# fragment
--8<-- "guides/testing/integration-tests/001/domain.py:event_log"
```

### Waiting for a condition with `drain`

When you drive the flow yourself, or need to wait for a later cascade to settle,
`drain` runs the test-mode engine until a predicate is satisfied. It replaces
the copy-pasted `for _ in range(N): Engine(...).run()` loop:

```python
# fragment
--8<-- "guides/testing/integration-tests/001/domain.py:drain"
```

`drain` is bounded by `max_cycles` (default 5) so a never-satisfied `until`
cannot hang the test. If the budget is exhausted before the condition settles,
`drain` returns and emits a `UserWarning`, so an unmet expectation is never
silently swallowed. An engine pass stops once nothing is left to process and
takes at most about a second, so raise `max_cycles` only for flows that
genuinely need more passes.

## Full-Flow Feature Files

Integration tests exercise complete flows from command to projection,
verifying that every layer works together through real infrastructure.

### Command Through to Projection

```gherkin
--8<-- "guides/testing/integration-tests/integration/features/order_flow.feature:feature"
```

### Persistence Round-Trip

```gherkin
--8<-- "guides/testing/integration-tests/integration/features/persistence.feature"
```

## Step Definitions for Integration Tests

Step definitions are written the same way as in application tests. They import
your domain and use `domain.process()` and `domain.repository_for()`:

```python
# fragment
--8<-- "guides/testing/integration-tests/integration/test_order_flow.py:steps"
```

The persistence feature's steps go in `tests/integration/test_persistence.py`:

```python
# fragment
--8<-- "guides/testing/integration-tests/integration/test_persistence.py:steps"
```

## Separating Integration Tests

Use Gherkin tags and pytest markers to separate integration tests from fast
in-memory tests:

```gherkin
@integration
Feature: Persistence
    ...
```

Run them selectively:

```shell
# Fast local development — skip integration tests
pytest tests/ -m "not integration"

# CI pipeline: run the integration folder in its own pytest run
pytest tests/ --ignore=tests/integration
pytest tests/integration/

# Run only integration tests
pytest tests/integration/
```

You can also separate them by directory structure:

```
tests/
├── conftest.py                  # Shared root fixtures
├── unit/                        # Domain model tests (always fast)
│   └── ...
├── bdd/                         # Application tests (in-memory)
│   └── ...
└── integration/                 # Integration tests (real infra)
    ├── conftest.py              # Real adapter configuration
    ├── features/
    │   ├── order_flow.feature
    │   └── persistence.feature
    ├── test_order_flow.py
    └── test_persistence.py
```

## Testing with Different Adapters

!!!tip "Prefer `--protean-env` for adapter switching"
    Instead of writing per-directory `conftest.py` overrides, consider using
    Protean's built-in **dual-mode testing** support. Define a `[memory]`
    overlay in `domain.toml` and switch modes from the command line:

    ```shell
    pytest --protean-env memory   # In-memory — fast, no Docker
    pytest                        # Real adapters — default (test) overlay
    ```

    No test code or fixture changes needed. The flag takes effect only when
    `PROTEAN_ENV` is unset: a value already set in your shell wins, so run
    `unset PROTEAN_ENV` first. See the
    [Dual-Mode Testing](../../patterns/dual-mode-testing.md) pattern for the
    complete setup.

To switch one adapter at a time, pick it from an environment variable. See
[Integration-Ready conftest.py](./fixtures-and-patterns.md#integration-ready-conftestpy).
The feature files and step definitions run unchanged against each adapter.

## Coverage Reporting

Run your full test suite with coverage to verify you're hitting the 100%
target on business logic:

```shell
# Run all tests with coverage, the integration folder in its own run
pytest --cov=myapp tests/ --ignore=tests/integration
pytest --cov=myapp --cov-append --cov-report=html tests/integration/

# Fail when the combined coverage is below a threshold
coverage report --fail-under=100
```

[Coverage reporting](./fixtures-and-patterns.md#coverage-reporting) shows how to
leave setup files out of the measurement.
