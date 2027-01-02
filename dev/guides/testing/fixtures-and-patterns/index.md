# Fixtures and Patterns

DDD CQRS ES

Reusable pytest fixtures and `conftest.py` recipes for Protean projects. A well-organized fixture hierarchy keeps tests focused and fast, and keeps boilerplate out of them.

## Protean's Pytest Plugin

Protean ships with a pytest plugin that is **automatically activated** when Protean is installed and needs no configuration. The plugin provides:

- **`--protean-env` CLI option**: Sets `PROTEAN_ENV` before pytest loads `conftest.py` (default: `test`), so `domain.toml` environment overlays are applied when Domain instances are constructed at import time. The option replaces a `PROTEAN_ENV` already set in your shell. Without the option, the shell's value applies.
- **Standard markers**: Registers `domain`, `application`, `integration`, `slow`, and `bdd` markers so `--strict-markers` accepts them without an error.

### `DomainFixture`

Protean also provides `DomainFixture`, a test lifecycle manager. It initializes the domain, creates and drops the database schema, and activates the domain context for each test. After each test it clears the data in the database providers, the brokers and the event store. Caches keep their data.

Import it from `protean.integrations.pytest`:

```
# fragment
from protean.integrations.pytest import DomainFixture
```

[`DomainFixture`](https://docs.proteanhq.com/dev/reference/api/testing/#domainfixture) has three methods: `setup()`, `teardown()` and `domain_context()`. The API page describes each one.

`teardown()` drops the tables of the configured database

`teardown()` drops the tables of whatever database the test configuration names. When `domain.toml` has no `[test]` overlay, the base configuration applies, and a test run drops the tables of your development database. Point the `[test]` overlay at a database used only for tests.

#### `setup()` warns about a broker that does not answer

`setup()` pings every configured broker once. For each broker that does not answer, it emits a `UserWarning` that names the broker and its URI, with any password shown as `***`:

```
UserWarning: Broker 'default' at redis://127.0.0.1:6379/15 did not answer a
ping. Tests that publish to it will fail, and the per-test reset cannot clear it.
```

When the broker has no URI, or its URI cannot be shown without risking part of the password, the warning names the broker's provider instead, as in `Broker 'default' (redis provider)`.

`setup()` still returns, so tests that never touch the broker keep running. The warning appears once, in pytest's warnings summary. Without it, a suite whose tests never publish passes with no visible sign of a down broker. When the per-test reset in `domain_context()` cannot clear the broker, it logs the failure and continues. pytest shows that log line only for failing tests.

A wrong password or a denied command also makes the ping fail, so check the broker's credentials as well as its host and port.

To fail the run instead, turn the warning into an error, either on the command line with `pytest -W error::UserWarning` or in your pytest configuration. Either form makes every `UserWarning` an error, not only this one:

```
[tool.pytest.ini_options]
filterwarnings = ["error::UserWarning"]
```

## The Root `conftest.py`

Every Protean test suite starts with a root `conftest.py` that initializes your application's domain. This is the single most important file in your test infrastructure.

### Minimal conftest.py

For projects that use only in-memory adapters (the default), `tests/conftest.py` looks like this. Here `domain` is your application's domain (`from myapp import domain`):

```
# fragment
import pytest
from myapp import domain

from protean.integrations.pytest import DomainFixture



@pytest.fixture(scope="session")
def app_fixture():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield
```

The examples on this page use the `User` and `Order` aggregates from that domain:

The `User` and `Order` aggregates under test

```
# fragment
type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    name: str = field(max_length=100)
    email: str | None = field(max_length=254, default=None)
    status: str = field(max_length=20, default="INACTIVE")

    def activate(self):
        if not self.email:
            raise ValidationError({"email": ["email required for activation"]})
        self.status = "ACTIVE"


domain.register(User)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: CustomerId
    items: list[OrderItemVO] = field(default_factory=list)
    total: float | None = None
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_id, items, total=None):
        order = cls(
            customer_id=customer_id, items=items, total=total, status="CONFIRMED"
        )
        order.raise_(
            OrderPlaced(order_id=order.order_id, customer_id=customer_id, items=items)
        )
        return order
```

The session-scoped `app_fixture` initializes the domain **once** for the entire test run. The per-test `_ctx` fixture activates the domain context and automatically resets all data (providers, brokers, event store) after each test. `domain.init()` (called inside `setup()`) registers each element class in the domain's folder and wires them automatically.

Two tests that each expect an empty store show the reset. Whichever test runs second fails if the first test's order is still there:

```
# fragment
from myapp import domain
from myapp.models import Order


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
```

Use `domain.toml` for test configuration

Instead of setting `event_processing` and `command_processing` in code, you can set both to `"sync"` in a `[test]` overlay. See [Add a `[memory]` overlay](#add-a-memory-overlay) for a file with both overlays. The pytest plugin sets `PROTEAN_ENV=test` by default, so these overrides are applied when the domain is constructed. A `PROTEAN_ENV` already set in your shell wins over that default.

### Integration-Ready conftest.py

For projects that test against both in-memory and real infrastructure, `tests/conftest.py` picks the database from an environment variable. Use this recipe when you need to switch one adapter at a time. To switch every adapter at once, use [dual-mode testing](#dual-mode-testing):

```
# fragment
import os

import pytest
from myapp import domain

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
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
    # Default: in-memory (no override needed)

    if "REDIS_URL" in os.environ:
        domain.config["brokers"]["default"] = {
            "provider": "redis",
            "URI": os.environ["REDIS_URL"],
        }

    if "MESSAGE_DB_URL" in os.environ:
        domain.config["event_store"] = {
            "provider": "message_db",
            "database_uri": os.environ["MESSAGE_DB_URL"],
        }

    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()  # calls domain.init() + creates schema
    yield fixture
    fixture.teardown()  # drops schema


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():  # resets all data on exit
        yield
```

`DomainFixture` handles everything: `setup()` calls `domain.init()` and creates database tables for all configured providers. `teardown()` drops them. `domain_context()` resets data in providers, brokers, and the event store after each test.

Switch adapters from the command line:

```
# Default: in-memory
pytest tests/

# With PostgreSQL
TEST_DB=postgresql DATABASE_URL=postgresql://localhost/myapp_test pytest tests/

# With SQLite
TEST_DB=sqlite pytest tests/
```

A test that reads the provider back confirms the switch took effect, so a typo in `TEST_DB` fails the run instead of quietly falling back to memory:

```
# fragment
import os

from myapp import domain
from myapp.models import User


def test_the_provider_follows_test_db():
    provider = domain.databases["default"].config["provider"]
    assert provider == os.environ.get("TEST_DB", "memory")
```

Set `REDIS_URL` to run the broker on Redis, and `MESSAGE_DB_URL` to run the event store on Message DB. Each works alone or together with `TEST_DB`.

`DomainFixture` clears each of them after every test, so point every URL at a server used only for tests.

## Element classes in tests

An application's tests use `DomainFixture` on the application's domain. `init()` registers every element class in the domain's folder, so the tests declare no element classes and register nothing.

A library's tests have no application domain. They declare element classes at module level, and a fixture builds a domain for each test. The fixture passes each class to `register()` with no options, calls `init(traverse=False)` and closes the domain after the test:

```
import pytest

from protean import Aggregate, Domain


class Customer(Aggregate):
    name: str


@pytest.fixture
def domain():
    domain = Domain(name="Library")
    domain.register(Customer)
    try:
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def test_a_customer_is_saved(domain):
    domain.repository_for(Customer).add(Customer(name="Ada"))

    assert domain.repository_for(Customer).query.all().total == 1
```

A class belongs to one live domain at a time. `domain.close()` releases the class, so the next test's domain can register it. The fixture calls `close()` in a `finally` block, so a step that raises still releases the class.

## Common Fixture Patterns

### Per-Test Data Cleanup

`DomainFixture.domain_context()` automatically resets data in all providers, brokers, and the event store after each test. If you use the recommended `_ctx` fixture pattern above, **no additional cleanup fixture is needed**.

If you are not using `DomainFixture` and need manual cleanup:

```
# fragment
@pytest.fixture(autouse=True)
def clean_data():
    yield
    # Reset all adapter data after each test
    for provider in domain.databases.values():
        provider.clear()
    for broker in domain.brokers.values():
        broker.clear()
    domain.event_store.clear()
```

Two tests that each expect an empty store show the cleanup works. Whichever runs second fails if data leaks between tests:

```
# fragment
from myapp import domain
from myapp.models import User, UserRegistered


# Each test expects an empty store, so whichever runs second fails without
# the cleanup fixture.
def test_alice_is_saved():
    assert domain.repository_for(User).query.all().total == 0
    domain.repository_for(User).add(User(name="Alice"))
    assert domain.repository_for(User).query.all().total == 1


def test_bob_is_saved():
    assert domain.repository_for(User).query.all().total == 0
    domain.repository_for(User).add(User(name="Bob"))
    assert domain.repository_for(User).query.all().total == 1
```

### Repository Helper

Provide quick access to repositories for assertions:

```
# fragment
from myapp import domain
from myapp.models import Order, User


@pytest.fixture
def user_repo():
    return domain.repository_for(User)


@pytest.fixture
def order_repo():
    return domain.repository_for(Order)
```

Use them in tests:

```
# fragment
def test_user_is_persisted(user_repo):
    user_repo.add(User(name="Alice", email="alice@example.com"))
    users = user_repo.query.all()
    assert len(users.items) == 1
```

### Shared BDD Steps

Steps that several feature files use go in a `conftest.py`. See [Shared steps in `conftest.py`](https://docs.proteanhq.com/dev/guides/testing/application-tests/#shared-steps-in-conftestpy).

### Custom Domain Configuration

Override specific configuration for a subset of tests using a separate `DomainFixture` in that directory's `conftest.py`:

```
# fragment
# tests/integration/conftest.py
import os

import pytest
from myapp import domain

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": os.environ["DATABASE_URL"],
    }
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": os.environ["REDIS_URL"],
    }
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield
```

This overrides the root-level domain fixture for all tests under `tests/integration/`. Set `DATABASE_URL` and `REDIS_URL` to servers used only for tests. `DomainFixture` creates the schema, drops it at teardown, and cleans up data after each test.

A test in the folder can check the adapters it runs on:

```
# fragment
# tests/integration/test_provider.py
from myapp import domain
from myapp.models import User

from protean.adapters.broker.redis import RedisBroker


def test_the_folder_uses_its_own_adapters():
    assert domain.databases["default"].config["provider"] == "postgresql"
    assert isinstance(domain.brokers["default"]._adapter, RedisBroker)


def test_a_user_round_trips():
    repo = domain.repository_for(User)
    assert repo.query.all().total == 0
    user = User(name="Alice")
    repo.add(user)
    assert repo.get(user.user_id).name == "Alice"
```

The override writes to the one `domain.config` that every test shares, and nothing restores it. In a single `pytest` run, tests outside `tests/integration/` that run after this fixture also use PostgreSQL and Redis. Run the integration folder in its own pytest run:

```
pytest tests/ --ignore=tests/integration
pytest tests/integration/
```

### Per-Test Global State Reset

If your domain uses module-level counters or caches, reset them between tests:

```
# fragment
counter = 0


@pytest.fixture(autouse=True)
def reset_counter():
    global counter
    counter = 0
    yield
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

Feature files can be organized by domain concept or by test module. The key is consistency:

| Pattern                                   | When to Use                                |
| ----------------------------------------- | ------------------------------------------ |
| Feature files next to test modules        | Small projects, few scenarios per concept  |
| Feature files in `features/` subdirectory | Larger projects, many scenarios            |
| Shared steps in parent `conftest.py`      | Steps reused across multiple test modules  |
| Steps in test module                      | Steps used only by that module's scenarios |

## Dual-Mode Testing

The `--protean-env` option selects a `domain.toml` environment overlay. The base configuration names your real adapters. The default `[test]` overlay gives the database, the event store and the broker a URI used only for tests, because [`DomainFixture`](#domainfixture) clears all three after each test. A `[memory]` overlay names the in-memory adapters. The same tests and the same `conftest.py` then run in both modes:

```
# Memory mode, with no Docker
pytest --protean-env memory

# Real mode, on the adapters that the base configuration names
pytest
```

The option applies before pytest loads `conftest.py`, so no folder needs its own `conftest.py` to switch adapters. The [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) pattern explains which tests work in both modes and when the modes differ.

### Add a `[memory]` overlay

Add a `[memory]` section to your `domain.toml` for each adapter that the base configuration names. This file has one database, one event store and one broker:

```
# Base configuration (development)
[databases.default]
provider = "postgresql"
database_uri = "postgresql://localhost/myapp_local"

[event_store]
provider = "message_db"
database_uri = "postgresql://localhost:5433/message_store"

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"

# Test overlay: separate stores for tests, sync processing
[test]
event_processing = "sync"
command_processing = "sync"

[test.databases.default]
database_uri = "postgresql://localhost/myapp_test"

[test.event_store]
database_uri = "postgresql://localhost:5433/message_store_test"

[test.brokers.default]
URI = "redis://localhost:6379/1"

# Memory overlay: all in-memory adapters
[memory]
event_processing = "sync"
command_processing = "sync"

[memory.databases.default]
provider = "memory"

[memory.event_store]
provider = "memory"

[memory.brokers.default]
provider = "inline"
```

Before the first run on real adapters, create the databases `myapp_test` and `message_store_test`, and install Message DB in `message_store_test`.

An adapter without a `[memory]` section keeps its real provider. For a second database named `reporting`, add `[memory.databases.reporting]` with `provider = "memory"`. For a cache named `default`, add `[memory.caches.default]` with `provider = "memory"`.

If your application has several bounded contexts, add `[memory]` sections to each domain's `domain.toml`, one for each adapter that domain uses.

### Run the tests in memory

Pass `--protean-env memory` to any pytest command:

```
# All tests, in-memory
pytest --protean-env memory

# One test directory
pytest tests/application/ --protean-env memory

# With verbose output
pytest --protean-env memory -v
```

### Add Makefile targets

Add a target for each command you run often:

```
test-memory: ## Run all tests with in-memory adapters (no Docker needed)
    pytest --protean-env memory

test-memory-fast: ## Run fast tests with in-memory adapters
    pytest -m "not slow" --protean-env memory
```

### Add a CI fast lane

Add a CI job that runs the tests in memory. The job has no service containers, so it starts sooner than the job that runs on real adapters:

```
# .github/workflows/ci.yml
name: CI

on: [push, pull_request]

jobs:
  test-memory:
    runs-on: ubuntu-latest
    # No services section, so the job needs no Docker
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --group test
      - run: uv run pytest --protean-env memory
```

Keep the CI job that runs on real adapters. The two jobs run in parallel, and the real-adapter job finds the problems that only a real adapter has.

## Running Tests Selectively

### By Directory

```
# Unit tests only (fast)
pytest tests/unit/

# BDD application tests only
pytest tests/bdd/

# Integration tests only
pytest tests/integration/
```

### By Gherkin Tag

Gherkin tags become pytest markers, so `-m` selects scenarios. See [Using tags for selective execution](https://docs.proteanhq.com/dev/guides/testing/application-tests/#using-tags-for-selective-execution).

### By Keyword

```
# Run tests matching a pattern
pytest tests/ -k "test_order"

# Run a specific test file
pytest tests/unit/test_book.py

# Run a specific test function
pytest tests/unit/test_book.py::test_publish_changes_status
```

### Useful pytest Flags

| Flag           | Purpose                       |
| -------------- | ----------------------------- |
| `-v`           | Verbose output                |
| `-x`           | Stop on first failure         |
| `--tb=short`   | Shorter tracebacks            |
| `-k "pattern"` | Run tests matching pattern    |
| `--lf`         | Re-run only last-failed tests |
| `--pdb`        | Drop into debugger on failure |

## Coverage Reporting

Name your package as the coverage source in your `pyproject.toml`, and leave out its setup files:

```
[tool.coverage.run]
source = ["myapp"]
omit = ["myapp/__init__.py", "myapp/config.py"]
```

Then run your tests with [coverage.py](https://coverage.readthedocs.io/), which `pytest-cov` also installs. The last command checks the 100% coverage target for your business logic:

```
# Run all tests with coverage
coverage run -m pytest tests/

# Write the HTML report to htmlcov/
coverage html

# Fail when coverage is below the threshold
coverage report --fail-under=100
```

## Freezing Time

Anything with a deadline, a lock expiry, or a retry backoff is awkward to test against the real clock. The usual workaround is to sleep just under the threshold and assert the thing has not happened yet. That workaround is a race: on a busy CI machine, the code can take longer than the margin you left.

Every domain holds a clock on `domain.clock`. Replace the clock, and any code reading `domain.clock` sees the time you set. Restore the original clock afterwards, or the frozen time leaks into every test that runs next:

```
# fragment
from datetime import UTC, datetime


class FrozenClock:
    """A `Clock` is anything with a `now()` returning an aware UTC datetime."""

    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment


@pytest.fixture
def frozen_clock():
    original = domain.clock
    domain.clock = FrozenClock(datetime(2030, 1, 1, tzinfo=UTC))
    yield domain.clock
    domain.clock = original
```

A deadline test then states its intent directly, with nothing to race:

```
# fragment
from datetime import timedelta

from protean.utils.eventing import MessageHeaders


def test_a_message_past_its_deadline_is_expired(frozen_clock):
    headers = MessageHeaders(deadline=frozen_clock.now() - timedelta(seconds=1))

    assert headers.is_expired()


def test_time_passing_expires_it(frozen_clock):
    headers = MessageHeaders(deadline=frozen_clock.now() + timedelta(hours=1))
    assert not headers.is_expired()

    frozen_clock.moment += timedelta(hours=2)  # move time, do not wait for it

    assert headers.is_expired()
```

The default is `SystemClock`, which returns `datetime.now(UTC)`, so a domain whose clock you have not replaced behaves exactly as before. `Clock` is a `Protocol`, so a stub does not subclass anything: a `now()` returning a timezone-aware UTC `datetime` is the whole contract. Both live in `protean.utils`.

Prefer replacing `domain.clock` to patching `datetime` at module scope. A patch replaces `datetime` only in the module you name, and it breaks as soon as the code moves. By contrast, Protean maintains the clock as a seam, a supported place where a test can replace the time.

## Anti-Patterns to Avoid

### Don't Mock Domain Objects

```
# fragment
# BAD: Mocking hides real behavior
def test_activation_with_a_mock():
    user = Mock(spec=User)
    user.status = "ACTIVE"
    user.activate()
    assert user.status == "ACTIVE"  # passes even if activate() is broken


# GOOD: Use real objects
def test_activation():
    user = User(name="John", email="john@example.com")
    user.activate()
    assert user.status == "ACTIVE"
```

### Don't Share State Between Tests

```
# fragment
# BAD: Module-level state without cleanup
users_created: list[User] = []


def test_one():
    users_created.append(User(name="Alice"))


def test_two():
    # users_created still has Alice from test_one!
    assert users_created == []  # fails without the fixture below


# GOOD: Use fixtures for cleanup
@pytest.fixture(autouse=True)
def reset_state():
    users_created.clear()
    yield
```

### Don't Test Framework Mechanics

Protean guarantees that fields, value objects, and event dispatch work correctly. Don't waste tests on behavior the framework already ensures:

```
# fragment
# BAD: Testing that a required field is required
def test_string_required():
    with pytest.raises(ValidationError):
        # name is required -- Protean already guarantees this
        User()  # type: ignore[call-arg]  # pyright: ignore[reportCallIssue]


# BAD: Testing value object immutability
def test_money_is_immutable():
    m = Money(amount=10.0)
    with pytest.raises(IncorrectUsageError):
        m.amount = 20.0  # Protean guarantees immutability


# GOOD: Test YOUR business rules and custom logic
def test_user_cannot_activate_without_email():
    user = User(name="John")
    with pytest.raises(ValidationError) as exc:
        user.activate()
    assert "email required for activation" in str(exc.value.messages)
```
