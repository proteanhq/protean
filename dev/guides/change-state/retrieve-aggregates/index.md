# Retrieve Aggregates

DDD CQRS ES

An aggregate can be retrieved with the repository's `get` method, if you know its identity:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    email: str = field(max_length=254)


domain.init()
with domain.domain_context():
    person = Person(
        id="1",  # (1)
        name="John Doe",
        email="john.doe@localhost",
    )
    domain.repository_for(Person).add(person)
```

1. Identity is explicitly set to **1**.

```
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (id: 1)>
```

`get` raises `ObjectNotFoundError` if no aggregate is found with the given identity.

To find an aggregate by a field value, use `find_by`, described in the next section. For a lookup that the built-in methods do not cover, define a business-oriented method on a custom repository. See the [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md) guide for details on defining custom repositories.

## Querying beyond `get`

Beyond `get`, every repository exposes convenience methods for querying:

- **`.query`**: Returns a QuerySet for building filtered, sorted, paginated queries.
- **`.find_by(**kwargs)`**: finds a single aggregate matching the given field values.
- **`.find(criteria)`**: Finds all aggregates matching a `Q` criteria expression. Returns a `ResultSet`.
- **`.exists(criteria)`**: Checks if any aggregate matches a `Q` criteria expression. Returns `True` or `False`.

These are available both on the repository instance returned by `domain.repository_for()` and inside custom repository methods via `self`.

## Sample data

For the purposes of this guide, assume that the following `Person` aggregates exist in the database:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    age: int = 21
    country: str | None = field(max_length=2, default=None)
```

The code below activates the domain and adds six people. The examples on this page query this data:

```
domain.init()

# Activate the domain for the queries that follow
context = domain.domain_context()
context.push()

repository = domain.repository_for(Person)

for person in [
    Person(name="John Doe", age=38, country="CA"),
    Person(name="John Roe", age=41, country="US"),
    Person(name="Jane Doe", age=36, country="CA"),
    Person(name="Baby Doe", age=3, country="CA"),
    Person(name="Boy Doe", age=8, country="CA"),
    Person(name="Girl Doe", age=11, country="CA"),
]:
    repository.add(person)
```

All queries below can be placed in [custom repository methods](https://docs.proteanhq.com/dev/guides/change-state/repositories/#defining-a-custom-repository).

## Finding a single aggregate

### `find_by`

Use `find_by` when you want to find a single aggregate matching one or more field values:

```
In [1]: person = repository.find_by(age=36, country="CA")

In [2]: person.name
Out[2]: 'Jane Doe'
```

`find_by` raises `ObjectNotFoundError` if no aggregates are found, and `TooManyObjectsError` when more than one aggregate matches.

### `find`

Use `find` to retrieve all aggregates matching a `Q` criteria expression. It accepts composable `Q` objects and returns a `ResultSet`:

```
from protean.utils.query import Q
```

```
In [1]: results = repository.find(Q(country="CA"))

In [2]: results.total
Out[2]: 5

In [3]: [p.name for p in results.items]
Out[3]: ['John Doe', 'Jane Doe', 'Baby Doe', 'Boy Doe', 'Girl Doe']
```

`find` is especially useful with composed criteria:

```
In [1]: results = repository.find(Q(country="CA") & Q(age__gte=18))

In [2]: [p.name for p in results.items]
Out[2]: ['John Doe', 'Jane Doe']
```

See [Composable Query Functions](#composable-query-functions) below for using `find()` with reusable, domain-named query criteria.

### `exists`

Use `exists` to check whether any aggregate matches. It runs the same query as `find` and checks whether any rows came back, so it still reads the matching aggregates:

```
In [1]: repository.exists(Q(country="US"))
Out[1]: True

In [2]: repository.exists(Q(country="UK"))
Out[2]: False
```

`exists` also accepts composed criteria:

```
# Inside a custom repository method
def has_adults_in_country(self, country: str) -> bool:
    return self.exists(Q(age__gte=18) & Q(country=country))
```

______________________________________________________________________

## QuerySet

Querying projections?

For projection queries, use `domain.view_for(ProjectionClass).query` instead. It returns a `ReadOnlyQuerySet` that enforces CQRS read-only access. See [Querying Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/#querying-projections).

A QuerySet represents a collection of objects from your database that can be filtered, ordered, and paginated. You access a QuerySet through the repository's `.query` property:

```
queryset = repository.query
```

QuerySets are **lazy**. They don't access the database until you actually need the data. This allows you to chain multiple operations efficiently without hitting the database repeatedly. Each method returns a new QuerySet clone, leaving the original unchanged.

### `filter` and `exclude`

`filter` narrows down the query results based on specified conditions. Multiple keyword arguments are ANDed together:

```
In [1]: people = repository.query.filter(age__gte=18, country="CA").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe']
```

`exclude` removes matching objects from the queryset:

```
In [1]: people = repository.query.exclude(country="US").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe', 'Baby Doe', 'Boy Doe', 'Girl Doe']
```

With several keyword arguments, `exclude` drops a record that matches any one of them. `exclude(country="US", age__gte=18)` drops every person in the US and every adult. To drop only adults in the US, negate a Q object, as described in [NOT](#not).

### Chaining operations

QuerySets can chain operations. Each chained call returns a new QuerySet. The original is never modified:

```
In [1]: adults_in_ca = repository.query.filter(age__gte=18).filter(country="CA").order_by("name").all().items

In [2]: [f"{person.name}, {person.age}" for person in adults_in_ca]
Out[2]: ['Jane Doe, 36', 'John Doe, 38']
```

### Using QuerySets in repository methods

In a real application, you would wrap QuerySet operations in repository methods with domain-meaningful names:

```
# fragment
class PersonRepository(Repository, part_of=Person):
    def adults_in_country(self, country_code):
        """Find all adults in the specified country."""
        return self.query.filter(age__gte=18, country=country_code).all().items

    def children_by_age(self, country_code=None):
        """Find all children ordered by age."""
        query = self.query.filter(age__lt=18)
        if country_code:
            query = query.filter(country=country_code)
        return query.order_by("age").all().items
```

## Filtering criteria

Queries use lookup suffixes appended to field names with double underscores (`__`) to express comparison operators. When no suffix is used, `exact` match is assumed.

- **`exact`**: Match exact value (default when no suffix is used). On a list or set field it takes a collection and compares the whole of it
- **`iexact`**: Case-insensitive exact match
- **`contains`**: Substring containment (case-sensitive). On a list or set field it takes a list and matches a row whose field holds every item in it
- **`icontains`**: Substring containment (case-insensitive)
- **`startswith`**: Starts with a given prefix
- **`endswith`**: Ends with a given suffix
- **`gt`**: Greater than
- **`gte`**: Greater than or equal to
- **`lt`**: Less than
- **`lte`**: Less than or equal to
- **`in`**: Value is in a given list. On a list or set field it takes a list of collections and matches a row equal to one of them
- **`isnull`**: Field is null (`True`) or not null (`False`)
- **`any`**: A list field contains any of the given values
- **`overlap`**: A list field shares any element with the given list

`tags=["a", "b"]` matches a row whose `tags` is `["a", "b"]`. `tags__in=[["a", "b"], []]` matches that row and a row whose `tags` is empty. On a list field, the order of the items and repeated items count. On a set field, neither counts, and a filter takes a set, a list or a tuple. An empty collection matches an empty one and never matches `None`.

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a `Dict` as JSON. On these databases, `exact` and `in` find no row for some values that Python calls equal:

- **SQLite, MariaDB and SQL Server**: These databases compare the JSON text. A dict does not match a stored dict with the same keys in another order, in a `Dict` field or inside a list. `[1, 2]` does not match a `list[float]` field that holds `[1.0, 2.0]`.
- **SQLite, MySQL, MariaDB and SQL Server**: `Decimal("10.5")` does not match a stored `Decimal("10.50")`. In a dict inside a `List()` field with no `content_type`, a `datetime` does not match the same instant stored with another UTC offset. The same holds for a `dict[str, datetime]` field that skips the [UTC rule](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime).

`exact` and `in` on a list or set field raise `IncorrectUsageError` for a single item, such as `tags="a"` or `tags__in=["a", "b"]`. To match one item on the memory, PostgreSQL and Elasticsearch adapters, use `tags__contains=["a"]`. The field must hold single values of a declared type, such as `list[str]`. `exact` also takes `None` or an `F` column reference on the databases that can compare them.

Two databases refuse some of these filters with `NotImplementedError`:

- **Elasticsearch**: It refuses `exact` and `in` on every list or set field, for any value except a single item. That includes `None` and an `F` column reference.
- **PostgreSQL**: It refuses `in`, and `exact` with any value except `None`, on a field it stores as `JSON`. Examples are a `Dict`, a list of dicts, a list of value objects, and a list with no item type. A single item on a list field still raises `IncorrectUsageError`.

On a list with no item type, such as `List()` or `list[Any]`, `any`, `overlap` and `contains` raise `NotImplementedError` on every adapter. They also raise it on a list or set whose [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list` for each item. On any other list that declares its item type, such as `list[str]`, the memory, PostgreSQL and Elasticsearch adapters compare the items. SQLite, MySQL, MariaDB and SQL Server store a list or set as JSON text. On these databases, `contains`, `any` and `overlap` on a list or set field raise `NotImplementedError`.

`tags__contains=["a", "b"]` matches a row whose `tags` holds both `"a"` and `"b"`. On every adapter, `contains` on a list or set field raises `IncorrectUsageError` for an empty list, a list that holds a list or `None`, and a value that is not a list, a tuple or an `F` column reference, such as `tags__contains="a"`. To match one item, pass a one-item list.

On Elasticsearch, a list or set of strings maps to `text` by default. On that mapping, `any` and `overlap` compare each given value with single lowercase words. They miss an item such as `"Urgent"` or `"2026-01-01"`, and `contains` matches it. The [Elasticsearch adapter page](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) lists the item types this applies to.

```
In [1]: repository.query.filter(name__contains="Doe").all().total
Out[1]: 5

In [2]: repository.query.filter(age__gt=10, age__lt=40).all().total
Out[2]: 3

In [3]: repository.query.filter(name__in=["John Doe", "Jane Doe"]).all().total
Out[3]: 2
```

Use the `isnull` lookup for fields that may be unset:

```
# fragment
class Article(Aggregate):
    title: str | None = field(max_length=100, default=None)
    archived_at: datetime | None = None



articles = domain.repository_for(Article)

# Aggregates whose `archived_at` timestamp has never been set
never_archived = articles.query.filter(archived_at__isnull=True).all().items

# Aggregates that have been archived
archived = articles.query.filter(archived_at__isnull=False).all().items
```

### Filtering on a value object

A query names an attribute of a value object by its path: the field name, two underscores, and the attribute name. `filter()`, `exclude()`, `order_by()`, `only()`, `find_by()` and `F` all take a path:

```
# fragment
class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


class Shipment(Aggregate):
    carrier: str | None = field(max_length=50, default=None)
    destination: Address | None = None



# Shipments to one city
to_pune = shipments.query.filter(destination__city="Pune").all().items

# A lookup goes after the attribute, and a sort takes the same path
to_pu = (
    shipments.query.filter(destination__city__startswith="Pu")
    .order_by("-destination__city")
    .all()
    .items
)
```

A query names a `Reference` field by its link. For `order = Reference(Order)`, the link is `order_id` when the identifier of `Order` is `id`, and `order_order_code` when it is `order_code`.

A query names the link of a child by `<parent>_id` when an annotated field of the parent with no `via` holds the child. For `items: list[OrderItem]` on `Order`, the link is `order_id`, whatever the identifier of `Order` is called.

A query names the attributes of the domain. A field's `referenced_as` option or the [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) sets a different name for the database. A stored name, such as `destination_city` or a renamed column, raises `KeyError`, and the message gives the name to use. An unknown name and a whole value object raise `KeyError` too.

### Comparing two fields with `F`

By default the right-hand side of a lookup is a literal value. To compare one field against **another field of the same aggregate**, wrap the other field's name in `F`:

```
# fragment
from protean import Aggregate, F

class Notification(Aggregate):
    retry_count: int = 0
    max_retries: int = 3



notifications = domain.repository_for(Notification)

# Notifications that still have retries left (retry_count < max_retries)
retrying = notifications.query.filter(retry_count__lt=F("max_retries")).all().items
```

`F` works with any comparison lookup (`exact`, `gt`, `gte`, `lt`, `lte`). The comparison is evaluated at the database, so no rows are fetched only to be discarded in Python. Only a bare field reference is supported: arithmetic (`F("a") + 1`) and functions are not.

Note

The in-memory and SQLAlchemy adapters resolve `F` to the referenced column. The Elasticsearch adapter raises `NotImplementedError` for `F`-bearing predicates, since column-to-column comparison there would need a script query.

Note

These lookups have database-specific implementations, and some are not supported on every adapter: `any`, `overlap`, `F()`, `contains` on a list or set field, and `exact` and `in` on a list, set or `Dict` field. See the [lookup support matrix](https://docs.proteanhq.com/dev/concepts/internals/query-system/#lookup-support-across-adapters) for which adapter supports what. An unsupported lookup raises `NotImplementedError`, so it never returns wrong results.

______________________________________________________________________

## Complex queries with Q objects

For queries that require OR conditions or negation, use Q objects from `protean.utils.query`:

```
from protean.utils.query import Q
```

### AND

Combine Q objects with `&` to require all conditions:

```
# People named "Doe" who are at least 18
people = repository.query.filter(Q(name__contains="Doe") & Q(age__gte=18)).all().items
```

This is equivalent to passing multiple keyword arguments to `filter()`, since keyword arguments are ANDed together by default.

### OR

Combine Q objects with `|` to match any condition:

```
# People who are under 5 OR over 40
people = repository.query.filter(Q(age__lt=5) | Q(age__gt=40)).all().items
```

### NOT

Negate a Q object with `~` to exclude matching records:

```
# Everyone except those in the US
people = repository.query.filter(~Q(country="US")).all().items
```

`~` negates the whole expression it wraps. `~(Q(country="US") | Q(country="CA"))` matches people in neither country. `~(Q(country="US") & Q(age__gte=18))` matches everyone except adults in the US. `~Q(country="US", age__gte=18)` means the same as the second expression.

On the memory and SQL providers, a negated comparison such as `~Q(country="US")` does not match a NULL value. `~(Q(country="US") & Q(age__gte=18))` leaves out an adult with no `country`, because the database cannot tell that the adult is outside the US. On Elasticsearch, a negated condition matches a document with no value for the field.

### Nesting

Q objects can be combined and nested to express complex criteria:

```
# (Adults in CA) OR (children in US)
people = (
    repository.query.filter(
        (Q(age__gte=18) & Q(country="CA")) | (Q(age__lt=18) & Q(country="US"))
    )
    .all()
    .items
)
```

### Mixing Q objects with keyword arguments

Q objects can be mixed with keyword arguments in `filter()`. The Q objects and keyword arguments are ANDed together:

```
# People in CA who are either named "John Doe" or under age 5
people = (
    repository.query.filter(Q(name="John Doe") | Q(age__lt=5), country="CA").all().items
)
```

## Composable query functions

When the same filter criteria appears in multiple places (a command handler, an event handler, a projector, a scheduled job) you can extract it into a plain Python function that returns a `Q` object. This gives you named, reusable, composable query criteria without any framework overhead:

```
# fragment
from protean.utils.query import Q

from datetime import UTC, datetime, timedelta
from decimal import Decimal

class Order(Aggregate):
    status: str = field(max_length=20, default="pending")
    total: float | None = None
    shipping_region: str | None = field(max_length=10, default=None)
    placed_at: datetime | None = None
    due_date: datetime | None = None


def overdue_orders(grace_days: int = 0) -> Q:
    """Orders past their payment deadline."""
    deadline = datetime.now(UTC) - timedelta(days=grace_days)
    return Q(status="pending", due_date__lt=deadline)


def high_value_orders(min_amount: Decimal = Decimal(1000)) -> Q:
    """Orders exceeding a monetary threshold."""
    return Q(total__gte=min_amount)


def in_region(region: str) -> Q:
    """Orders shipping to a specific region."""
    return Q(shipping_region=region)


def recent_orders(within_days: int = 7) -> Q:
    """Orders placed in the last few days."""
    return Q(placed_at__gte=datetime.now(UTC) - timedelta(days=within_days))
```

These functions compose naturally with `&`, `|`, and `~`:

```
# fragment
repo = domain.repository_for(Order)

# Find all overdue orders
overdue = repo.find(overdue_orders())

# Compose: overdue AND high-value
critical = repo.find(overdue_orders(grace_days=3) & high_value_orders(5000))

# Compose: high-value in a specific region
regional = repo.find(high_value_orders() & in_region("US"))

# Negate: orders that are NOT recent
stale = repo.find(~recent_orders(within_days=7))

# Check existence
needs_escalation = repo.exists(overdue_orders() & high_value_orders(5000))
```

The same functions work with the QuerySet API when you need ordering or pagination:

```
# fragment
results = (
    repo.query.filter(overdue_orders() & in_region("US"))
    .order_by("-total")
    .limit(20)
    .all()
)
```

And inside custom repository methods:

```
# fragment
class OrderRepository(Repository, part_of=Order):
    def critical_orders(self) -> list:
        return self.find(overdue_orders(grace_days=3) & high_value_orders(5000)).items

    def has_overdue_in_region(self, region: str) -> bool:
        return self.exists(overdue_orders() & in_region(region))
```

Plain Q-returning functions give you most of the formal [Specification Pattern](https://martinfowler.com/apsupp/spec.pdf)'s value (named, composable, testable query criteria) with zero framework complexity. The Q functions are regular Python: easy to write, easy to test, and easy to understand.

### Structuring as specifications

Sometimes you need both database queries *and* in-memory evaluation of the same business rule. For example, you query overdue orders from the database and also check inside an event handler whether a single order is overdue. You can structure your query criteria as specification classes:

```
from abc import ABC, abstractmethod

from protean.utils.query import Q

class Specification(ABC):
    """Base class for domain query specifications."""

    @abstractmethod
    def to_query(self) -> Q:
        """Return Q criteria for database queries."""
        ...

    @abstractmethod
    def is_satisfied_by(self, entity) -> bool:
        """Test whether an entity matches this rule in memory."""
        ...

    def __and__(self, other: "Specification") -> "Specification":
        return _And(self, other)

    def __or__(self, other: "Specification") -> "Specification":
        return _Or(self, other)

    def __invert__(self) -> "Specification":
        return _Not(self)


class _And(Specification):
    def __init__(self, left, right):
        self.left, self.right = left, right

    def to_query(self) -> Q:
        return self.left.to_query() & self.right.to_query()

    def is_satisfied_by(self, entity) -> bool:
        return self.left.is_satisfied_by(entity) and self.right.is_satisfied_by(entity)


class _Or(Specification):
    def __init__(self, left, right):
        self.left, self.right = left, right

    def to_query(self) -> Q:
        return self.left.to_query() | self.right.to_query()

    def is_satisfied_by(self, entity) -> bool:
        return self.left.is_satisfied_by(entity) or self.right.is_satisfied_by(entity)


class _Not(Specification):
    def __init__(self, spec):
        self.spec = spec

    def to_query(self) -> Q:
        return ~self.spec.to_query()

    def is_satisfied_by(self, entity) -> bool:
        return not self.spec.is_satisfied_by(entity)
```

With this base class in place, define concrete specifications for your domain:

```
# fragment
class OverdueOrders(Specification):
    def __init__(self, grace_days: int = 0):
        self.grace_period = timedelta(days=grace_days)

    def to_query(self) -> Q:
        deadline = datetime.now(UTC) - self.grace_period
        return Q(status="pending", due_date__lt=deadline)

    def is_satisfied_by(self, order) -> bool:
        deadline = datetime.now(UTC) - self.grace_period
        return order.status == "pending" and order.due_date < deadline


class HighValueOrders(Specification):
    def __init__(self, min_amount: Decimal = Decimal(1000)):
        self.min_amount = min_amount

    def to_query(self) -> Q:
        return Q(total__gte=self.min_amount)

    def is_satisfied_by(self, order) -> bool:
        return order.total >= self.min_amount
```

Use `to_query()` with `find()` for database queries, and `is_satisfied_by()` for in-memory checks:

```
# fragment
# Database query
critical = OverdueOrders(grace_days=3) & HighValueOrders(min_amount=5000)
results = repo.find(critical.to_query())


# In-memory check (no database hit)
def remind_if_overdue(order):
    if OverdueOrders().is_satisfied_by(order):
        send_reminder(order)
```

Tip

Start with plain Q-returning functions. Switch to specification classes only when you need `is_satisfied_by()` for in-memory evaluation alongside database queries.

## Sorting results

Use `order_by()` to sort results by one or more fields. Prefix a field name with `-` for descending order:

```
In [1]: people = repository.query.order_by("-age").all().items

In [2]: [(person.name, person.age) for person in people]
Out[2]:
[('John Roe', 41),
 ('John Doe', 38),
 ('Jane Doe', 36),
 ('Girl Doe', 11),
 ('Boy Doe', 8),
 ('Baby Doe', 3)]
```

You can sort by multiple fields by passing a list:

```
# Sort by country ascending, then age descending
people = repository.query.order_by(["country", "-age"]).all().items
```

An empty field (`None`) sorts after every value in ascending order, and before every value in descending order. The in-memory adapter and every SQL database sort it this way. Elasticsearch puts empty fields last in both directions.

SQLite, MySQL, MariaDB and SQL Server sort an empty field first by default. Protean adds a key to each sort on an optional field to place empty fields last. A plain index does not hold that key. For each declared `Index` that covers an optional field, Protean builds a second index on SQLite, MySQL 8.0.13 and later, MariaDB and SQL Server. The second index holds the key and takes the first index's name with an `_nl` suffix. Protean shortens a name that is too long for the database and ends it with a hash. The database can then serve a sort on the index's fields from the second index. Protean skips the second index when its extra key parts would pass the database's key limits. MySQL and MariaDB allow 16 key parts and 3072 bytes. SQL Server allows 32 key columns and 1700 bytes. Protean builds no second index on MySQL before 8.0.13. PostgreSQL places empty fields this way already and gets no second index. Set `null_sort_indexes = false` on the database's `[databases.<name>]` block to build only the declared index. Sorts return the same order without the second index. The database sorts the matching rows itself.

## Pagination

### Controlling result size

By default, Protean limits the number of records returned by a query to 100. You can control this behavior in several ways.

**Setting a default limit on the class statement:**

```
# fragment
class Person(Aggregate, limit=50):
    # Queries will return at most 50 records by default
    id: int = field(identifier=True)
    name: str = field(max_length=50)
```

Setting the limit to `None` removes the limit entirely.

**Applying a limit at query time:**

```
# Limit to 10 records
limited_query = repository.query.limit(10).all()

# Remove limit entirely
unlimited_query = repository.query.limit(None).all()
```

Note

A limit set on the class statement becomes the default for all queries on that element. You can always override it at query time using `limit()`.

### Limit and offset

Combine `limit` with `offset` for pagination:

```
def get_page(self, page_number, page_size=10):
    """Get a specific page of results."""
    offset = (page_number - 1) * page_size
    return self.query.offset(offset).limit(page_size).all()
```

### Pagination navigation

The result provides pagination properties for navigating through pages:

```
result = repository.query.offset(10).limit(10).all()

page = result.page  # Current page number (1-indexed)
page_size = result.page_size  # Number of items per page (alias for limit)
total_pages = result.total_pages  # Total number of pages
has_next = result.has_next  # True if more pages exist beyond the current one
has_prev = result.has_prev  # True if this page has items and is not the first page
```

## Evaluating a QuerySet

A QuerySet is lazy. It does not hit the database until it is **evaluated**. Evaluation is triggered when you:

- Call **`.all()`**, returns a ResultSet
- **Iterate**: `for person in queryset: ...`
- Check **length**: `len(queryset)`
- Check **truthiness**: `bool(queryset)` or `if queryset: ...`
- **Slice**: `queryset[0]` or `queryset[0:5]`
- Check **containment**: `person in queryset`
- Access **properties**: `.total`, `.items`, `.first`, `.last`, `.has_next`, `.has_prev`, `.page`, `.page_size`, `.total_pages`

Once evaluated, results are cached internally. Call `.all()` again to force a fresh database query.

### QuerySet properties

These properties are available on the QuerySet itself and trigger evaluation on first access:

- **`total`**: Total count of matching records (int)
- **`items`**: List of result entity objects
- **`first`**: First result, or `None` if empty
- **`last`**: Last result, or `None` if empty
- **`has_next`**: `True` if more pages exist
- **`has_prev`**: `True` if this page has items and is not the first page
- **`page`**: Current page number (1-indexed, int)
- **`page_size`**: Items per page, or `None` when unlimited (alias for `limit`)
- **`total_pages`**: Total number of pages (0 when no results)

```
In [1]: query = repository.query.filter(country="CA").order_by("age")

In [2]: query.total
Out[2]: 5

In [3]: query.first.name
Out[3]: 'Baby Doe'

In [4]: query.last.name
Out[4]: 'John Doe'
```

## Counting matches

When you only need *how many* records match, `count()` issues a single `SELECT COUNT(*)` (or the adapter's equivalent) without projecting columns or materializing entities:

```
In [1]: repository.query.filter(country="CA").count()
Out[1]: 5
```

`count()` ignores `offset`, `limit`, and `order_by`, since none of them affect the number of matching rows. Prefer it over `len(queryset)` or `.all().total` when you don't need the rows themselves: those evaluate the full query and build entity objects, while `count()` asks the database for the number alone.

### Fetching items without a total

`all()` normally reports both the page of `items` and the `total` count of matching rows. On some adapters (SQLAlchemy) the total requires a second `COUNT` round-trip. When you only need the items and can disregard `ResultSet.total`, pass `with_total=False` to skip that round-trip:

```
# Only the rows are needed, so the separate count query is skipped
youngest = (
    repository.query.filter(country="CA").order_by("age").limit(2).all(with_total=False)
)
items = youngest.items
```

With `with_total=False`, the memory and SQLAlchemy adapters set `total` to the number of items on the page. Elasticsearch returns the full count with every search, so it still sets `total` to the number of matching rows.

## Projecting fields with `only`

When you need a few columns rather than whole aggregates, `only()` restricts the query to the named fields (the identifier is always included) and returns read-only `Record` objects instead of fully materialized entities:

```
records = repository.query.filter(country="CA").only("name", "age").all().items
```

```
In [1]: record = repository.query.only("name").all().first
In [2]: record.name
Out[2]: 'John Doe'
In [3]: record.id          # identifier is always projected
Out[3]: '8c2e...'
In [4]: record["name"]     # item access works too
Out[4]: 'John Doe'
```

This avoids loading large columns (JSON blobs, long text) on read-optimized paths such as cleanups, exports, and per-field statistics. Each adapter prunes the fetch natively: SQLAlchemy with `load_only`, Elasticsearch with `_source` filtering, and the in-memory store when it builds the result.

A `Record` is intentionally **not** a domain entity. It carries no behavior, runs no invariants, and cannot be saved. Reading a field that was not projected raises an error rather than returning a silent `None`, so a missing projection is never mistaken for a null value:

```
# fragment
record = repository.query.only("name").all().first
record.age          # AttributeError: 'age' was not projected
record.name = "X"   # NotSupportedError: Records are read-only
```

Because a `Record` is not an entity, `only()` cannot be combined with the entity-loading operations `update()` and `delete()`; both raise `NotSupportedError`. `count()` works with `only()`, because a projection makes no difference to a count. `raw()` ignores any projection and always returns full entities.

Calling `only()` again replaces the projection (projections do not compose); calling it with no arguments clears the projection and restores full-entity loading. See the [QuerySet API reference](https://docs.proteanhq.com/dev/api/queryset/index.md) for every attribute and method of `Record`.

## Bulk operations

QuerySets provide methods for updating and deleting multiple records at once.

### `update`

Deprecated in 0.18.0, removed in 0.20.0

`update()` patches fields straight onto the store, so the change never goes through a behaviour method on the aggregate. As a result, the events that change should raise never fire. Calling it emits a `RemovedInProtean020Warning`. Load each match, invoke a behaviour method on it, and persist it with `repository.add()`. See the [migration note](https://docs.proteanhq.com/dev/reference/migration/v0-18/#daoupdate-and-querysetupdate-are-deprecated).

Updates each matching object individually: it loads every entity and triggers callbacks and validations:

```
count = repository.query.filter(country="CA", age__lt=18).update(country="XX")
```

Returns the number of objects matched.

### `delete`

Deletes each matching object individually: it loads every entity first:

```
count = repository.query.filter(country="XX").delete()
```

Returns the number of objects deleted.

## ResultSet

The `.all()` method returns a `ResultSet` instance. This class prevents DAO-specific data structures from leaking into the domain layer. [`ResultSet`](https://docs.proteanhq.com/dev/api/queryset/#resultset) in the API reference lists its attributes, properties and methods.

```
In [1]: result = repository.query.all()

In [2]: result
Out[2]: <ResultSet: 6 items>

In [3]: result.to_dict()
Out[3]:
{'offset': 0,
 'limit': 100,
 'total': 6,
 'page': 1,
 'page_size': 100,
 'total_pages': 1,
 'has_next': False,
 'has_prev': False,
 'items': [<Person: Person object (id: 84cac5ae-8272-4936-aa45-9342abe05513)>,
  <Person: Person object (id: aec03bb7-a97d-4722-9e10-fa5c324aa69b)>,
  <Person: Person object (id: 0b6314e9-e9b0-4456-bf04-1b0e05af1bf2)>,
  <Person: Person object (id: 1be4b9cd-deb0-4c07-bdfc-b2dba119f7a0)>,
  <Person: Person object (id: c5730eb0-9638-4d9d-8617-c2b3270be859)>,
  <Person: Person object (id: 4683a592-ffd5-4f01-84bc-02401c785922)>]}
```

## Checks on load

A load from the database builds each aggregate from its stored values, and runs the field checks and the `post` invariants on it. An event-sourced aggregate is replayed from its [snapshot](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md) and events instead.

When a stored value breaks a field check, the load raises `ValidationError` keyed by the field:

```
In [1]: repository.get("1")
ValidationError: {'name': ['String should have at most 50 characters']}
```

A broken `post` invariant raises `ValidationError` with the key that the invariant uses. [Rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) skips a few field checks, such as the length limit of a UUID identifier.

Stored data can break a check after you tighten a rule, or after a script writes to the database directly. Correct the stored rows with a data migration.

A database load takes the identifier, times, `init=False` values and version from the stored record. It runs no `pre` invariant.

To copy an aggregate, pass its `to_dict()` to `from_dict` with `rebuild=True`:

```
# fragment
data = person.to_dict()
copy = Person.from_dict(data, rebuild=True)
```

`to_dict()` leaves out the link of a `Reference` field. The copy holds `None` in an optional `Reference` to another aggregate, and `from_dict` raises `ValidationError` for a `Reference` declared with `required=True`. Add the link to the dict:

```
# fragment
data = {**order.to_dict(), "customer_id": order.customer_id}
copy = Order.from_dict(data, rebuild=True)
```

`from_dict` treats a field of an event-sourced aggregate that no event has set by its kind:

- A `timestamp()` field stays unset in the copy.
- A list of child entities is empty, and `from_dict` raises `ValidationError` when a [check of the field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#options) refuses an empty list.
- A field with a constant default holds that value, and a field with a `list`, `set` or `dict` factory holds an empty collection.
- Any other field holds `None`, and `from_dict` raises `ValidationError` when the field does not accept `None`.

See [rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode).

## Raw queries

For database-specific queries that cannot be expressed through the QuerySet API, use `raw()`:

```
results = repository.query.raw('{"name": "John Doe", "age__gte": 18}')
```

The query format is database-specific: a JSON string for the memory adapter, SQL for SQLAlchemy, etc. All other query options (`order_by`, `offset`, `limit`) are ignored for raw queries.

On SQLAlchemy, `raw(query, data)` binds the values in a `data` mapping to named placeholders such as `:name`, so pass user input through `data`. The memory adapter has no placeholders and raises `NotSupportedError` when `data` is not empty. Both adapters raise `IncorrectUsageError` when `data` is neither `None` nor a mapping.

Warning

Raw queries bypass Protean's query abstraction and are tied to a specific database technology. Use them sparingly and only when the QuerySet API cannot express your query.

## Query performance

When a query filters or sorts on the same fields repeatedly, it needs a database index to stay fast as the table grows. Without an index, the database falls back to a full scan. Declare the indexes a query path needs on the aggregate itself:

```
# fragment
from protean import Index


class Customer(Aggregate, indexes=[Index("country", "age", desc=("age",))]):
    country: str | None = field(max_length=2, default=None)
    age: int | None = None
```

This backs `filter(country="US").order_by("-age")` with a single index. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) for the full workflow and [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) for choosing what to index.

______________________________________________________________________

See also

**Concept overview:** [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): The role of repositories in DDD and how Protean implements the pattern.

**Related guides:**

- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Define custom repositories with domain-named query methods.
- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Save and update aggregates through repositories.
- [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md): Index the fields your queries filter and sort on.
