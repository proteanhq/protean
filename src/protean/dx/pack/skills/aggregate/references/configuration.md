# Aggregate Configuration Options

## Passing options

Pass every option as a class keyword:

```python
class Order(Aggregate, database="default"):
    ...
```

An inner `class Meta:` on the aggregate raises `ConfigurationError`. Use class keywords.

## Configuration Options

### `abstract`

**Type:** `bool`
**Default:** `False`

Marks an aggregate as abstract. Abstract aggregates cannot be instantiated and must be subclassed.

```python
from datetime import datetime, timezone

from protean import Aggregate
from protean.exceptions import NotSupportedError


def utc_now():
    return datetime.now(timezone.utc)


domain = Domain(name="Abstract")

class TimeStamped(Aggregate, abstract=True):
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

class User(TimeStamped):
    name: str = field(max_length=100)

domain.init()

with domain.domain_context():
    user = User(name="John")  # OK

    try:
        TimeStamped()
    except NotSupportedError:
        print("Abstract aggregates cannot be instantiated")
```

**Related:** See [assets/aggregate_inheritance/domain.py](../assets/aggregate_inheritance/domain.py) for examples.

---

### `auto_add_id_field`

**Type:** `bool`
**Default:** `True`

Controls whether Protean automatically adds an `id` field as the identifier.

```python
domain = Domain(name="AutoId")

# Default behavior - Protean adds an id field
class Order(Aggregate):
    customer_id: str
# Has an `id` field, and Protean generates its value

# Custom identifier
class Product(Aggregate, auto_add_id_field=False):
    sku: str = field(identifier=True, max_length=50)
    name: str = field(max_length=100)
# No auto id field
```

Use it for a natural identifier such as a SKU, an email or an account number. If set to `False`, declare your own field with `field(identifier=True)`. Without one the aggregate has no identity field at all, and nothing raises at registration.

**Related:** See [assets/aggregate_inheritance/domain.py](../assets/aggregate_inheritance/domain.py) for abstract base without ID.

---

### `database`

**Type:** `str`
**Default:** `"default"`

Names the database the aggregate is persisted to. The value is a key in the `databases` section of the domain config. Each entry in that section names its adapter by its registered name (`memory`, `sqlite`, `postgresql`, `mssql`, `mysql`, `elasticsearch`), not by a class path.

```toml
# In domain.toml
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///primary.db"

[databases.orders_db]
provider = "postgresql"
database_uri = "postgresql://localhost/orders"

[databases.analytics_db]
provider = "elasticsearch"
database_uri = "http://localhost:9200"
```

```python
domain = Domain(name="Database")

# Use a specific database
class Order(Aggregate, database="orders_db"):
    ...

# Another aggregate uses different database
class OrderReport(Aggregate, database="analytics_db"):
    ...
```

At least one provider named `"default"` must be configured.

---

### Custom database models

**Default:** Protean generates the model

`Order.meta_.schema_name` holds the snake-case version of
the class name (`order`). To set the table or collection name yourself,
declare a database model against the aggregate as `class Name(DatabaseModel, part_of=Aggregate)`.

Declare only the columns you want to control. Protean fills in the rest of the
aggregate's fields, and `schema_name` on the database model sets the table name.

```python
from sqlalchemy import Column, Text

from protean import Aggregate, DatabaseModel

domain = Domain(name="DatabaseModel")

class User(Aggregate):
    email: str = field(max_length=255)
    full_name: str = field(max_length=200)

class CustomUserModel(DatabaseModel, part_of=User, schema_name="users"):
    email = Column(Text, unique=True)
```

**Important:**
- Declare the model as `class Name(DatabaseModel, part_of=<Aggregate>)`.
- Every column must match a field declared on the aggregate. A column for
  anything else is rejected at registration with `IncorrectUsageError`.
- Custom models are provider-specific (a SQLAlchemy model won't work with
  Elasticsearch)

---

### `stream_category`

**Type:** `str`
**Default:** Snake-case version of class name, prefixed with the domain name

Names the stream the aggregate's events and commands are written to. The event store, the handlers and the subscriptions all find the aggregate's messages by it. Protean prefixes the value with the domain name at registration, so in a domain named `test` the aggregate below has the category `test::order`.

```python
domain = Domain(name="StreamCategory")

# Default: stream category is "<domain>::order"
class Order(Aggregate):
    ...

# Custom: stream category is "<domain>::customer_orders"
class Order(Aggregate, stream_category="customer_orders"):
    ...
```

**Event sourcing:**

```python
domain = Domain(name="EventSourced")

# Event-sourced aggregate
class Order(Aggregate, event_sourced=True, stream_category="order"):
    ...

# In a domain named `test`:
# Events are stored in: test::order-{aggregate_id}
# Commands are sent to: test::order:command-{aggregate_id}
```

**Related:** See [Stream Categories](https://docs.proteanhq.com/concepts/async-processing/stream-categories/) documentation.

---

## Common Patterns

### Abstract Base with No ID

```python
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc)


domain = Domain(name="AuditedEntity")

class AuditedEntity(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = field(default_factory=utc_now)
    created_by: str | None = field(max_length=100, default=None)
```

## Related

- [Aggregate Inheritance](../assets/aggregate_inheritance/domain.py)
- [Stream Categories](https://docs.proteanhq.com/concepts/async-processing/stream-categories/)
- [Database Providers](https://docs.proteanhq.com/reference/adapters/database/)
