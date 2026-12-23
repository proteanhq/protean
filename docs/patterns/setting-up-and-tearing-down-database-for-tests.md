# Setting Up and Tearing Down Databases for Tests

## The Problem

Integration tests that touch real databases are essential for verifying that your domain model works correctly with actual persistence infrastructure. But they introduce problems that in-memory tests do not have:

- **Data leaks between tests**: A test that creates an `Order` leaves that order in the database for the next test to find. Tests that pass in isolation start failing when run together, and the failures change depending on execution order.

- **Missing schema**: The first test runs against a database that has no
  tables. Without explicit schema setup, every test fails with a "table not
  found" error, or worse, passes silently because some code catches the
  exception and swallows it.

- **Stale schema**: After adding a new field to an aggregate, the database tables still reflect the old schema. Tests pass locally because the developer remembered to recreate the tables, but fail in CI where the database is fresh.

- **Forgotten infrastructure cleanup**: Database tables get created and reset, but the broker still holds messages from the previous test. An event handler fires unexpectedly because a message was left over from three tests ago.

- **Slow test suites**: Creating and dropping the entire database schema before every single test is correct but slow. A test suite that takes 30 seconds with in-memory adapters takes 10 minutes against PostgreSQL because of schema overhead.

These problems share a root cause: **the lifecycles of database schema and test data are not managed separately.** Schema changes rarely (only when the domain model changes), but data changes in every test. Treating them the same leads to either correctness problems (no cleanup) or performance problems (full recreation per test).

---

## The Pattern

Separate the **schema lifecycle** from the **data lifecycle**:

1. **Schema** (tables, indexes, constraints) is created once at the start of the test session and dropped once at the end. This is the expensive operation, but it only happens twice per test run.

2. **Data** (rows, messages, events) is reset after every test. This
   is cheap. The reset truncates tables and flushes in-memory stores, and
   leaves them in place.

3. **Database providers, brokers and the event store** are cleaned up, as well as the database tables. A test that publishes an event to a broker is just as capable of leaking state as one that writes a row to PostgreSQL. `DomainFixture` does not reset caches, so caches keep their data between tests.

```
Session start:   create schema for all providers
                      ↓
Test 1:          run test → reset data in all providers, brokers, event stores
                      ↓
Test 2:          run test → reset data in all providers, brokers, event stores
                      ↓
...
                      ↓
Session end:     drop schema for all providers
```

---

## How Protean Supports This

The domain and its databases, brokers and event store have lifecycle methods for this separation:

### Databases

| Method | Purpose |
|--------|---------|
| `domain.setup_database()` | Create tables, indexes, and constraints for all registered aggregates, entities, and projections in every managed database, and the event store's tables when the event store declares `SCHEMA_MANAGEMENT` |
| `domain.drop_database()` | Drop all tables and schema objects in every managed database, and the event store's tables when the event store declares `SCHEMA_MANAGEMENT` |
| `provider.clear()`, for each `provider` in `domain.databases.values()` | Truncate all tables, preserving schema |

### Brokers (`domain.brokers`)

| Method | Purpose |
|--------|---------|
| `broker.clear()` | Flush all messages and consumer group state |

### Event Store (`domain.event_store`)

| Method | Purpose |
|--------|---------|
| `domain.event_store.clear()` | Flush all stored events |

The in-memory adapters implement these same methods as no-ops or simple dictionary clears, so the same fixture code works regardless of which adapter is active.

---

## `DomainFixture`: The Recommended Approach

Protean provides `DomainFixture` (from `protean.integrations.pytest`) that encapsulates the pattern described above. `DomainFixture` initializes the domain, creates the schema, and drops the schema. After each test it clears the data in the database providers, the brokers and the event store. Caches keep their data.

[`DomainFixture`](../api/testing.md#domainfixture) in the API reference describes
each method. `teardown()` drops the tables of whatever database the test
configuration names, so read
[the warning in the fixtures guide](../guides/testing/fixtures-and-patterns.md#domainfixture)
before you point it at a database.

---

## Applying the Pattern

### In-Memory Only

The simplest configuration. No schema management is needed because in-memory adapters have no persistent schema. In `tests/conftest.py`:

```python
# fragment
--8<-- "patterns/setting-up-and-tearing-down-database-for-tests/in_memory/conftest.py:conftest"
```

This is sufficient for most development workflows. The domain is initialized once, and `domain_context()` resets all data between tests automatically.

Two tests that each expect an empty store show the reset. Whichever test runs second fails if the first test's order is still there:

```python
# fragment
--8<-- "patterns/setting-up-and-tearing-down-database-for-tests/in_memory/test_orders.py:tests"
```

---

### Other Setups

The fixtures guide has a `conftest.py` for each of these:

- [Pick the infrastructure per run](../guides/testing/fixtures-and-patterns.md#integration-ready-conftestpy):
  One environment variable selects the database, and can bring in a real broker
  and event store with it.
- [Separate unit and integration folders](../guides/testing/fixtures-and-patterns.md#custom-domain-configuration):
  The unit tests stay in memory, and the integration folder overrides the
  adapters.

!!! tip "Prefer `--protean-env` for whole-suite switching"
    To switch every adapter between in-memory and real infrastructure at
    once, Protean's `--protean-env` flag is simpler than manual environment
    variables. Define a `[memory]` overlay in `domain.toml` and run
    `pytest --protean-env memory`. The flag takes effect only when
    `PROTEAN_ENV` is unset: a value already set in your shell wins, so run
    `unset PROTEAN_ENV` first. See [Dual-Mode Testing](dual-mode-testing.md)
    for the full setup.

---

## Common Anti-Patterns

### No Data Reset

```python
# fragment
# WRONG: No cleanup between tests
@pytest.fixture(autouse=True, scope="session")
def setup_database():
    domain.init()
    with domain.domain_context():
        domain.setup_database()
        yield
        domain.drop_database()

# Tests leak data into each other:
def test_create_order():
    repo = domain.repository_for(Order)
    repo.add(Order(customer_id="c1", total=100))

def test_no_orders_exist():
    repo = domain.repository_for(Order)
    orders = repo.query.all()
    assert len(orders.items) == 0  # FAILS: order from previous test
```

Fix: use `DomainFixture.domain_context()`, which resets all data automatically. Or add a `function`-scoped `clean_data` fixture that calls `clear()` on all providers, brokers and the event store.

### Recreating Schema Per Test

```python
# fragment
# WRONG: Schema creation on every test is extremely slow
@pytest.fixture(autouse=True)
def setup_database():
    domain.init()
    with domain.domain_context():
        domain.setup_database()
        yield
        domain.drop_database()
```

A fixture that recreates the schema per test is correct but slow. If you have 500 tests, you create and drop the entire schema 500 times. Use `DomainFixture` (which is session-scoped) or move schema operations to `scope="session"` and use `provider.clear()` per test instead.

### Forgetting Broker and Event Store Cleanup

```python
# fragment
# WRONG: Only resets database, not broker
@pytest.fixture(autouse=True)
def clean_data():
    yield
    for provider in domain.databases.values():
        provider.clear()
    # Broker still has messages from the previous test!
```

If your test raises domain events that are published to a broker, the broker accumulates messages across tests. Use `DomainFixture.domain_context()`, which resets the database providers, the brokers and the event store, or reset every provider, broker and the event store yourself:

```python
# fragment
--8<-- "patterns/setting-up-and-tearing-down-database-for-tests/manual_cleanup/conftest.py:clean_data"
```

Each pair of tests below expects an empty database, broker stream, and event store at the start, so the second test of a pair fails if a store kept data. The last line of `clean_data` empties the event store. A provider reset leaves the event store as it was, because the memory event store keeps its messages in its own list and MessageDB keeps them in its own database:

```python
# fragment
--8<-- "patterns/setting-up-and-tearing-down-database-for-tests/manual_cleanup/test_cleanup.py:tests"
```

---

## Summary

The recommended approach is to use `DomainFixture` from `protean.integrations.pytest`, which handles all lifecycle management automatically:

| Concern | `DomainFixture` Method | Scope |
|---------|------------------------|-------|
| Domain init + schema creation | `setup()` | Once per session |
| Schema teardown | `teardown()` | Once per session |
| Data cleanup (database providers, brokers, event store) | `domain_context()` exit | After every test |

`DomainFixture` calls these adapter methods:

| Concern | Adapter Method | Scope |
|---------|----------|-------|
| Schema creation | `domain.setup_database()` | Once per session |
| Schema teardown | `domain.drop_database()` | Once per session |
| Data truncation | `domain.truncate_database()` | On demand |
| Data cleanup (database) | `provider.clear()` | After every test |
| Data cleanup (broker) | `broker.clear()` | After every test |
| Data cleanup (event store) | `event_store.clear()` | After every test |

`domain.truncate_database()` deletes all rows from every table while preserving
the schema. It is also available as a CLI command (`protean db truncate`) for
use outside of tests, for example, to reset a development database without
dropping and recreating tables.

**The key principle: create schema once, reset data often.** This gives you the correctness of full isolation with the performance of shared infrastructure.

For fixture organization patterns, test layout conventions, and additional recipes, see [Fixtures and Patterns](../guides/testing/fixtures-and-patterns.md).

To run the same test suite against both in-memory and real adapters with zero
code changes, see [Dual-Mode Testing](dual-mode-testing.md).
