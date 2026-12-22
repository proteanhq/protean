# Setting Up and Tearing Down Databases for Tests

## The Problem

Integration tests that touch real databases are essential for verifying that your domain model works correctly with actual persistence infrastructure. But they introduce problems that in-memory tests do not have:

- **Data leaks between tests**: A test that creates an `Order` leaves that order in the database for the next test to find. Tests that pass in isolation start failing when run together, and the failures change depending on execution order.
- **Missing schema**: The first test runs against a database that has no tables. Without explicit schema setup, every test fails with a "table not found" error, or worse, passes silently because some code catches the exception and swallows it.
- **Stale schema**: After adding a new field to an aggregate, the database tables still reflect the old schema. Tests pass locally because the developer remembered to recreate the tables, but fail in CI where the database is fresh.
- **Forgotten infrastructure cleanup**: Database tables get created and reset, but the broker still holds messages from the previous test. An event handler fires unexpectedly because a message was left over from three tests ago.
- **Slow test suites**: Creating and dropping the entire database schema before every single test is correct but slow. A test suite that takes 30 seconds with in-memory adapters takes 10 minutes against PostgreSQL because of schema overhead.

These problems share a root cause: **the lifecycles of database schema and test data are not managed separately.** Schema changes rarely (only when the domain model changes), but data changes in every test. Treating them the same leads to either correctness problems (no cleanup) or performance problems (full recreation per test).

______________________________________________________________________

## The Pattern

Separate the **schema lifecycle** from the **data lifecycle**:

1. **Schema** (tables, indexes, constraints) is created once at the start of the test session and dropped once at the end. This is the expensive operation, but it only happens twice per test run.
1. **Data** (rows, messages, events) is reset after every test. This is cheap. The reset truncates tables and flushes in-memory stores, and leaves them in place.
1. **Database providers, brokers and the event store** are cleaned up, as well as the database tables. A test that publishes an event to a broker is just as capable of leaking state as one that writes a row to PostgreSQL. `DomainFixture` does not reset caches, so caches keep their data between tests.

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

______________________________________________________________________

## How Protean Supports This

The domain and its databases, brokers and event store have lifecycle methods for this separation:

### Databases

| Method                                                                 | Purpose                                                                                                                                                                                                    |
| ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `domain.setup_database()`                                              | Create tables, indexes, and constraints for all registered aggregates, entities, and projections in every managed database, and the event store's tables when the event store declares `SCHEMA_MANAGEMENT` |
| `domain.drop_database()`                                               | Drop all tables and schema objects in every managed database, and the event store's tables when the event store declares `SCHEMA_MANAGEMENT`                                                               |
| `provider.clear()`, for each `provider` in `domain.databases.values()` | Truncate all tables, preserving schema                                                                                                                                                                     |

### Brokers (`domain.brokers`)

| Method           | Purpose                                     |
| ---------------- | ------------------------------------------- |
| `broker.clear()` | Flush all messages and consumer group state |

### Event Store (`domain.event_store`)

| Method                       | Purpose                 |
| ---------------------------- | ----------------------- |
| `domain.event_store.clear()` | Flush all stored events |

The in-memory adapters implement these same methods as no-ops or simple dictionary clears, so the same fixture code works regardless of which adapter is active.

______________________________________________________________________

## `DomainFixture`: The Recommended Approach

Protean provides `DomainFixture` (from `protean.integrations.pytest`) that encapsulates the pattern described above. `DomainFixture` initializes the domain, creates the schema, and drops the schema. After each test it clears the data in the database providers, the brokers and the event store. Caches keep their data.

```
from protean.integrations.pytest import DomainFixture
```

| Method             | What It Does                                                                                                                                 |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `setup()`          | Calls `domain.init()` and creates database schema via `domain.setup_database()`                                                              |
| `teardown()`       | Drops database schema via `domain.drop_database()`, then closes the domain                                                                   |
| `domain_context()` | Context manager that activates the domain context, yields the domain, and on exit resets all data in providers, brokers, and the event store |

`teardown()` drops the tables of the configured database

`teardown()` drops the tables of whatever database the test configuration names. When `domain.toml` has no `[test]` overlay, the base configuration applies, and a test run drops the tables of your development database. Point the `[test]` overlay at a database used only for tests.

With `DomainFixture`, you get the session-scoped schema lifecycle and per-test data cleanup from two fixtures in `tests/conftest.py`:

```
# fragment
import pytest
from orderdesk import domain

from protean.integrations.pytest import DomainFixture



@pytest.fixture(scope="session")
def app_fixture():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()  # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():  # resets all data on exit
        yield
```

The recipes below show how to apply `DomainFixture` to various scenarios.

______________________________________________________________________

## Applying the Pattern

### Recipe 1: In-Memory Only

The simplest configuration. No schema management is needed because in-memory adapters have no persistent schema. In `tests/conftest.py`:

```
# fragment
import pytest
from orderdesk import domain

from protean.integrations.pytest import DomainFixture



@pytest.fixture(scope="session")
def app_fixture():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()  # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():  # resets all data on exit
        yield
```

This is sufficient for most development workflows. The domain is initialized once, and `domain_context()` resets all data between tests automatically.

Two tests that each expect an empty store show the reset. Whichever test runs second fails if the first test's order is still there:

```
# fragment
from orderdesk import Order, domain


# Each test starts by checking the store is empty, so whichever runs second
# fails if the first test's order leaked into it.
def test_first_order_is_saved():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    repo.add(Order(customer_id="c1", total=100.0))
    assert repo.query.all().total == 1


def test_second_order_is_saved():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    repo.add(Order(customer_id="c2", total=250.0))
    assert repo.query.all().total == 1


def test_the_domain_runs_events_and_commands_in_process():
    assert domain.config["event_processing"] == "sync"
    assert domain.config["command_processing"] == "sync"
```

______________________________________________________________________

### Recipe 2: Single Real Database

When testing against PostgreSQL, SQLite, or Elasticsearch, `DomainFixture` handles schema creation and teardown automatically. In `tests/conftest.py`:

```
# fragment
import pytest

from protean.integrations.pytest import DomainFixture

from orderdesk import domain


@pytest.fixture(scope="session")
def app_fixture():
    """Create schema once for the entire test session."""
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": "postgresql://postgres:postgres@localhost:5432/orderdesk_test",
    }
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()    # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    """Reset data after every test."""
    with app_fixture.domain_context():  # resets all data on exit
        yield
```

`DomainFixture.setup()` calls `domain.init()` and creates tables for every configured provider. `teardown()` drops them. `domain_context()` resets data after each test. Schema creation happens once; data cleanup happens hundreds of times, but it is fast because it only truncates.

______________________________________________________________________

### Recipe 3: Switch Between In-Memory and Real Database

Prefer `--protean-env` for whole-suite switching

To switch every adapter between in-memory and real infrastructure at once, Protean's `--protean-env` flag is simpler than manual environment variables. Define a `[memory]` overlay in `domain.toml` and run `pytest --protean-env memory`. The flag takes effect only when `PROTEAN_ENV` is unset: a value already set in your shell wins, so run `unset PROTEAN_ENV` first. See [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) for the full setup.

The recipe below is useful when you need to switch individual adapters independently or control adapter selection per-directory. Use an environment variable to control which adapter runs, in `tests/conftest.py`:

```
# fragment
import os

import pytest
from orderdesk import domain

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    """Configure and initialize the domain for the test session."""
    db_provider = os.environ.get("TEST_DB", "memory")

    if db_provider == "postgresql":
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": os.environ["DATABASE_URL"],
        }
    elif db_provider == "sqlite":
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite:///test.db",
        }
    # Default: in-memory (no config override needed)

    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    """Reset data after every test, regardless of adapter."""
    with app_fixture.domain_context():
        yield
```

A test can read which provider the run uses. With `TEST_DB=sqlite`, the test below proves the run reached SQLite:

```
# fragment
import os

from orderdesk import Order, domain


def test_the_provider_follows_test_db():
    provider = domain.databases["default"].config["provider"]
    assert provider == os.environ.get("TEST_DB", "memory")


# Each test starts by checking the table is empty, so whichever runs second
# fails if data leaked from the first. On SQLite the first query also fails
# if setup() did not create the table.
def test_first_order_round_trips():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    order = Order(customer_id="c1", total=100.0)
    repo.add(order)
    assert repo.get(order.id).total == 100.0


def test_second_order_round_trips():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    order = Order(customer_id="c2", total=250.0)
    repo.add(order)
    assert repo.get(order.id).total == 250.0
```

Run from the command line:

```
# Fast local development (in-memory)
pytest tests/

# Integration tests against PostgreSQL
TEST_DB=postgresql DATABASE_URL=postgresql://localhost/orderdesk_test pytest tests/

# Integration tests against SQLite
TEST_DB=sqlite pytest tests/
```

______________________________________________________________________

### Recipe 4: Full Infrastructure (Database + Broker + Event Store)

Production systems often use a real database, a message broker, and an event store. `DomainFixture` manages all three automatically. In `tests/conftest.py`:

```
# fragment
import os

import pytest

from protean.integrations.pytest import DomainFixture

from orderdesk import domain


@pytest.fixture(scope="session")
def app_fixture():
    """Set up all infrastructure for the test session."""
    if os.environ.get("TEST_INFRA") == "full":
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": os.environ["DATABASE_URL"],
        }
        domain.config["brokers"]["default"] = {
            "provider": "redis",
            "URI": os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        }
        domain.config["event_store"] = {
            "provider": "message_db",
            "database_uri": os.environ["MESSAGE_DB_URL"],
        }

    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()    # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    """Reset data across all infrastructure after every test."""
    with app_fixture.domain_context():  # resets providers, brokers, event store
        yield
```

```
# In-memory only
pytest tests/

# Full infrastructure
TEST_INFRA=full \
  DATABASE_URL=postgresql://localhost/orderdesk_test \
  MESSAGE_DB_URL=postgresql://localhost/message_store \
  pytest tests/
```

______________________________________________________________________

### Recipe 5: Separate Unit and Integration Fixtures

For larger projects, separate `conftest.py` files allow unit tests to run with in-memory adapters while integration tests use real infrastructure, without environment variables.

```
tests/
├── conftest.py              # Shared: domain init with in-memory adapters
├── unit/
│   └── test_order.py        # Uses in-memory adapters from root conftest
└── integration/
    ├── conftest.py           # Override: real database config
    └── test_order_persistence.py
```

Root conftest (in-memory), in `tests/conftest.py`:

```
# fragment
import pytest
from orderdesk import domain

from protean.integrations.pytest import DomainFixture



@pytest.fixture(scope="session")
def app_fixture():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()  # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():  # resets all data on exit
        yield
```

Integration conftest (real database), in `tests/integration/conftest.py`:

```
# fragment
import pytest

from protean.integrations.pytest import DomainFixture

from orderdesk import domain


@pytest.fixture(scope="session")
def app_fixture():
    """Override root conftest for integration tests."""
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": "postgresql://postgres:postgres@localhost:5432/orderdesk_test",
    }
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()    # domain.init() + create schema
    yield fixture
    fixture.teardown()  # drop schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    """Reset data after each integration test."""
    with app_fixture.domain_context():  # resets providers, brokers, event store
        yield
```

Run selectively:

```
# Fast unit tests only
pytest tests/unit/

# Integration tests only (requires running services)
pytest tests/integration/
```

Run the two folders in separate pytest runs. Both conftests change the same `domain` object. So in a single `pytest tests/` run, the unit tests that run after the integration tests keep the integration fixture's database setting.

______________________________________________________________________

## Common Anti-Patterns

### No Data Reset

```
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

```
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

```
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

```
# fragment
@pytest.fixture(autouse=True)
def clean_data():
    yield
    for provider in domain.databases.values():
        provider.clear()
    for broker in domain.brokers.values():
        broker.clear()
    domain.event_store.clear()
```

Each pair of tests below expects an empty database, broker stream, and event store at the start, so the second test of a pair fails if a store kept data. The last line of `clean_data` empties the event store. A provider reset leaves the event store as it was, because the memory event store keeps its messages in its own list and MessageDB keeps them in its own database:

```
# fragment
from orderdesk import Order, OrderPlaced, domain

# Each pair of tests expects an empty store at the start, so whichever test
# runs second fails if clean_data did not reset that store.


def test_first_order_is_saved():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    repo.add(Order(customer_id="c1", total=100.0))
    assert repo.query.all().total == 1


def test_second_order_is_saved():
    repo = domain.repository_for(Order)
    assert repo.query.all().total == 0
    repo.add(Order(customer_id="c2", total=250.0))
    assert repo.query.all().total == 1


# A consumer group reads a stream from its start, so each test uses its own
# group and finds the other test's message unless the broker was reset.
def test_first_message_is_published():
    broker = domain.brokers["default"]
    assert broker.read("orders", "first", 10) == []
    broker.publish("orders", {"order_id": "o1"})
    assert len(broker.read("orders", "first", 10)) == 1


def test_second_message_is_published():
    broker = domain.brokers["default"]
    assert broker.read("orders", "second", 10) == []
    broker.publish("orders", {"order_id": "o2"})
    assert len(broker.read("orders", "second", 10)) == 1


def _place_order(customer_id):
    order = Order(customer_id=customer_id, total=100.0)
    order.raise_(OrderPlaced(order_id=order.id))
    domain.repository_for(Order).add(order)


def test_first_event_is_stored():
    store = domain.event_store
    assert list(store.read_all()) == []
    _place_order("c1")
    assert len(list(store.read_all())) == 1


def test_second_event_is_stored():
    store = domain.event_store
    assert list(store.read_all()) == []
    _place_order("c2")
    assert len(list(store.read_all())) == 1
```

______________________________________________________________________

## Summary

The recommended approach is to use `DomainFixture` from `protean.integrations.pytest`, which handles all lifecycle management automatically:

| Concern                                                 | `DomainFixture` Method  | Scope            |
| ------------------------------------------------------- | ----------------------- | ---------------- |
| Domain init + schema creation                           | `setup()`               | Once per session |
| Schema teardown                                         | `teardown()`            | Once per session |
| Data cleanup (database providers, brokers, event store) | `domain_context()` exit | After every test |

`DomainFixture` calls these adapter methods:

| Concern                    | Adapter Method               | Scope            |
| -------------------------- | ---------------------------- | ---------------- |
| Schema creation            | `domain.setup_database()`    | Once per session |
| Schema teardown            | `domain.drop_database()`     | Once per session |
| Data truncation            | `domain.truncate_database()` | On demand        |
| Data cleanup (database)    | `provider.clear()`           | After every test |
| Data cleanup (broker)      | `broker.clear()`             | After every test |
| Data cleanup (event store) | `event_store.clear()`        | After every test |

`domain.truncate_database()` deletes all rows from every table while preserving the schema. It is also available as a CLI command (`protean db truncate`) for use outside of tests, for example, to reset a development database without dropping and recreating tables.

**The key principle: create schema once, reset data often.** This gives you the correctness of full isolation with the performance of shared infrastructure.

For fixture organization patterns, test layout conventions, and additional recipes, see [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md).

To run the same test suite against both in-memory and real adapters with zero code changes, see [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md).
