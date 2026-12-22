# Fixtures and Patterns

DDD CQRS ES

Reusable pytest fixtures and `conftest.py` recipes for Protean projects. A well-organized fixture hierarchy keeps tests focused and fast, and keeps boilerplate out of them.

## Protean's Pytest Plugin

Protean ships with a pytest plugin that is **automatically activated** when Protean is installed and needs no configuration. The plugin provides:

- **`--protean-env` CLI option**: Sets `PROTEAN_ENV` before test collection (default: `test`), so `domain.toml` environment overlays are applied when Domain instances are constructed at import time. The plugin sets the variable only when it is unset: a `PROTEAN_ENV` already set in your shell wins over the option and over its `test` default. Run `unset PROTEAN_ENV` before `pytest --protean-env`.
- **Standard markers**: Registers `domain`, `application`, `integration`, `slow`, and `bdd` markers so `--strict-markers` accepts them without an error.

### `DomainFixture`

Protean also provides `DomainFixture`, a test lifecycle manager. It initializes the domain, creates and drops the database schema, and activates the domain context for each test. After each test it clears the data in the database providers, the brokers and the event store. Caches keep their data.

Import it from `protean.integrations.pytest`:

```
# fragment
from protean.integrations.pytest import DomainFixture
```

`DomainFixture` provides three methods:

| Method             | What It Does                                                                                                                                 |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `setup()`          | Calls `domain.init()`, creates database schema via `domain.setup_database()`, and warns about any broker that does not answer a ping         |
| `teardown()`       | Drops database schema via `domain.drop_database()`, then closes the domain                                                                   |
| `domain_context()` | Context manager that activates the domain context, yields the domain, and on exit resets all data in providers, brokers, and the event store |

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

The examples in this section use the `User` aggregate from that domain:

The `User` aggregate under test

```
# fragment
class User(Aggregate):
    name: String(max_length=100, required=True)
    email: String(max_length=254)
    status: String(max_length=20, default="INACTIVE")

    def activate(self):
        if not self.email:
            raise ValidationError({"email": ["email required for activation"]})
        self.status = "ACTIVE"


domain.register(User)
```

The session-scoped `app_fixture` initializes the domain **once** for the entire test run. The per-test `_ctx` fixture activates the domain context and automatically resets all data (providers, brokers, event store) after each test. `domain.init()` (called inside `setup()`) registers each element class in the domain's folder and wires them automatically.

Use `domain.toml` for test configuration

Instead of setting `event_processing` and `command_processing` in code, you can define a `[test]` section in your `domain.toml`:

```
[test]
event_processing = "sync"
command_processing = "sync"
```

The pytest plugin sets `PROTEAN_ENV=test` by default, so these overrides are applied when the domain is constructed. A `PROTEAN_ENV` already set in your shell wins over that default.

### Integration-Ready conftest.py

For projects that test against both in-memory and real infrastructure, `tests/conftest.py` picks the database from an environment variable:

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

## Element classes in tests

An application's tests use `DomainFixture` on the application's domain. `init()` registers every element class in the domain's folder, so the tests declare no element classes and register nothing.

A library's tests have no application domain. They declare element classes at module level, and a fixture builds a domain for each test. The fixture passes each class to `register()` with no options, calls `init(traverse=False)` and closes the domain after the test:

```
import pytest

from protean import Aggregate, Domain
from protean.fields import String


class Customer(Aggregate):
    name = String(required=True)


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

Steps that appear across multiple feature files belong in `conftest.py`. pytest-bdd discovers step definitions defined there automatically.

```
# fragment
# tests/bdd/conftest.py
from pytest_bdd import given


@given("the domain is initialized")
def domain_initialized():
    """The root conftest has already initialized the domain."""
```

The domain is already initialized by the root `conftest.py` via `DomainFixture`. BDD-level conftest files only need to define shared steps.

Put domain-specific shared steps in the `conftest.py` of their own directory, such as `tests/bdd/ordering/conftest.py`:

```
# fragment
# tests/bdd/ordering/conftest.py
from myapp import domain
from myapp.models import Book, Customer, Inventory, Money
from pytest_bdd import given, parsers


@given(
    parsers.parse('a customer "{name}"'),
    target_fixture="customer",
)
def existing_customer(name):
    customer = Customer(name=name)
    domain.repository_for(Customer).add(customer)
    return customer


@given(
    parsers.parse('a book "{title}" with {stock:d} copies in stock'),
    target_fixture="book",
)
def book_in_stock(title, stock):
    book = Book(title=title, author="Test Author", price=Money(amount=15.99))
    domain.repository_for(Book).add(book)
    inventory = Inventory(book_id=book.id, title=title, quantity=stock)
    domain.repository_for(Inventory).add(inventory)
    return book
```

These steps are available to all test modules under `tests/bdd/ordering/` without re-definition. The step hierarchy follows pytest's `conftest.py` discovery:

```
tests/bdd/conftest.py             -> steps available everywhere
tests/bdd/ordering/conftest.py    -> steps available in ordering/ tests
tests/bdd/registration/conftest.py -> steps available in registration/ tests
```

### Custom Domain Configuration

Override specific configuration for a subset of tests using a separate `DomainFixture` in that directory's `conftest.py`:

```
# fragment
# tests/integration/conftest.py
import pytest

from protean.integrations.pytest import DomainFixture

from myapp import domain


@pytest.fixture(scope="session")
def app_fixture():
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": "postgresql://postgres:postgres@localhost:5432/myapp_test",
    }
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": "redis://localhost:6379/0",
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

This overrides the root-level domain fixture for all tests under `tests/integration/`. `DomainFixture` creates the schema, drops it at teardown, and cleans up data after each test.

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

Protean's recommended approach for switching between in-memory and real infrastructure is `--protean-env`, which selects a `domain.toml` environment overlay. Test code and fixtures stay the same in both modes:

```
# Memory mode — fast, no Docker needed
pytest --protean-env memory

# Real mode — default (test), requires infrastructure
pytest
```

This works by activating different `domain.toml` environment overlays. Add a `[memory]` section to your `domain.toml` that overrides all adapter providers to their in-memory equivalents:

```
# In your domain.toml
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

Because `--protean-env` applies before test collection, a single `conftest.py` works for both modes, with no per-directory overrides. The option takes effect only when `PROTEAN_ENV` is unset in your shell. A value already set there wins, so run `unset PROTEAN_ENV` first. The "Integration-Ready conftest" recipe above still works, but `--protean-env` is the cleaner approach for most projects.

See the [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) pattern for the complete setup, CI configuration, and multi-domain guidance.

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

```
# Run only scenarios tagged @ordering
pytest tests/bdd/ -m ordering

# Run smoke tests, skip slow scenarios
pytest tests/bdd/ -m "smoke and not slow"
```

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

Run your test suite with coverage to verify that your business logic meets the 100% coverage target:

```
# Run all tests with coverage
pytest --cov=myapp --cov-report=html tests/

# Run with a minimum coverage threshold
pytest --cov=myapp --cov-fail-under=100 tests/
```

Exclude setup files from coverage in your `pyproject.toml`:

```
[tool.coverage.run]
source = ["myapp"]
omit = ["myapp/__init__.py", "myapp/config.py"]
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
user = Mock(spec=User)
user.status = "ACTIVE"

# GOOD: Use real objects
user = User(name="John", email="john@example.com")
user.activate()
assert user.status == "ACTIVE"
```

### Don't Share State Between Tests

```
# fragment
# BAD: Module-level state without cleanup
users_created = []

def test_one():
    users_created.append(User(name="Alice"))

def test_two():
    # users_created still has Alice from test_one!
    assert users_created == []  # fails after test_one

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
# BAD: Testing that required=True works
def test_string_required():
    with pytest.raises(ValidationError):
        User()  # name is required -- Protean already guarantees this

# BAD: Testing value object immutability
def test_money_is_immutable():
    m = Money(amount=10.0)
    with pytest.raises(InvalidOperationError):
        m.amount = 20.0  # Protean guarantees immutability

# GOOD: Test YOUR business rules and custom logic
def test_user_cannot_activate_without_email():
    user = User(name="John")
    with pytest.raises(ValidationError) as exc:
        user.activate()
    assert "email required for activation" in str(exc.value.messages)
```
