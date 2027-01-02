# Retrieve Aggregates

DDD CQRS ES

Here is how to load an [aggregate](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) and how to query for a list of them. To learn what a repository is for, see [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md).

## Get an aggregate by its identity

Pass the identity to the repository's `get()`:

```
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)


domain.init()
with domain.domain_context():
    person = Person(
        person_id="1",  # (1)
        name="John Doe",
        email="john.doe@localhost",
    )
    domain.repository_for(Person).add(person)
```

1. Identity is explicitly set to **1**.

```
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (person_id: 1)>
```

`get()` raises `ObjectNotFoundError` when no aggregate has that identity.

## Load the sample data

The examples below query this `Person` aggregate:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    age: int = 21
    country: str | None = field(max_length=2, default=None)
```

Activate the domain and add six people:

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

In your application, put each query in a method of a [custom repository](https://docs.proteanhq.com/dev/guides/change-state/repositories/#defining-a-custom-repository), and call it on `self` instead of `repository`.

## Find one aggregate by its fields

Pass one or more field values to `find_by()`:

```
In [1]: person = repository.find_by(age=36, country="CA")

In [2]: person.name
Out[2]: 'Jane Doe'
```

`find_by()` raises `ObjectNotFoundError` when nothing matches, and `TooManyObjectsError` when more than one aggregate matches.

## Find the matches

Import `Q`, and pass a condition to `find()`:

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

Join two conditions with `&` to require both:

```
In [1]: results = repository.find(Q(country="CA") & Q(age__gte=18))

In [2]: [p.name for p in results.items]
Out[2]: ['John Doe', 'Jane Doe']
```

`find()` returns a [`ResultSet`](https://docs.proteanhq.com/dev/reference/api/queryset/#resultset). It holds at most 100 items, unless the aggregate sets another `limit`. Its `total` counts every match. [Page through results](#pagination) shows how to get the rest.

## Check that a match exists

Pass a condition to `exists()`:

```
In [1]: repository.exists(Q(country="US"))
Out[1]: True

In [2]: repository.exists(Q(country="UK"))
Out[2]: False
```

It returns `False` when nothing matches, and raises no error. It takes joined conditions too:

```
# Inside a custom repository method
def has_adults_in_country(self, country: str) -> bool:
    return self.exists(Q(age__gte=18) & Q(country=country))
```

## Build a query

Start from the repository's `query` when you need to sort, page or count. It returns a [`QuerySet`](https://docs.proteanhq.com/dev/reference/api/queryset/index.md):

```
queryset = repository.query
```

To query a projection, start from [`domain.view_for(ProjectionClass).query`](https://docs.proteanhq.com/dev/guides/consume-state/projections/#querying-projections) instead.

### Filter and exclude records

Call `filter()` to keep the records that match every condition. Call `all()` to run the query:

```
In [1]: people = repository.query.filter(age__gte=18, country="CA").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe']
```

Call `exclude()` to drop the records that match:

```
In [1]: people = repository.query.exclude(country="US").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe', 'Baby Doe', 'Boy Doe', 'Girl Doe']
```

With several conditions, `exclude()` drops a record that matches any one of them. `exclude(country="US", age__gte=18)` drops every person in the US and every adult. To drop only the adults in the US, [negate a `Q` object](#not).

On every database, `exclude(country="US")` keeps a person with no `country`. To get only people with a `country`, add a filter on `isnull`:

```
query = repository.query.exclude(country="US")
people = query.filter(country__isnull=False).all().items
```

### Chain calls

Each call returns a new QuerySet and leaves the original as it was, so you can chain calls:

```
In [1]: adults_in_ca = repository.query.filter(age__gte=18).filter(country="CA").order_by("name").all().items

In [2]: [f"{person.name}, {person.age}" for person in adults_in_ca]
Out[2]: ['Jane Doe, 36', 'John Doe, 38']
```

[Lazy evaluation and caching](https://docs.proteanhq.com/dev/concepts/internals/query-system/#lazy-evaluation-and-caching) explains when a chain reads the database.

### Name the query in a repository

Give each query a method with a name from your domain:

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

## Choose a lookup

Add a lookup to a field name after two underscores. A field name alone means `exact`:

```
In [1]: repository.query.filter(name__contains="Doe").all().total
Out[1]: 5

In [2]: repository.query.filter(age__gt=10, age__lt=40).all().total
Out[2]: 3

In [3]: repository.query.filter(name__in=["John Doe", "Jane Doe"]).all().total
Out[3]: 2
```

[Lookups](https://docs.proteanhq.com/dev/reference/api/queryset/#lookups) lists every lookup. To match an item in a list field, pass a list to `contains`, as in `tags__contains=["a"]`. Not every database can run a lookup on a list, set or dict field. A lookup that the database does not register raises `NotImplementedError`. [Lookup support](https://docs.proteanhq.com/dev/concepts/internals/query-system/#lookup-support-across-adapters) gives the result of each other case for your database.

Use `isnull` for a field that may be unset:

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

### Filter on a value object

Name an attribute of a value object by its path: the field name, two underscores, and the attribute name. `filter()`, `exclude()`, `order_by()`, `only()`, `find_by()` and `F` all take a path:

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

Use the names of the domain. A stored name, such as `destination_city` or a [renamed column](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column), raises `KeyError`, and the message gives the name to use. An unknown name and a whole value object raise `KeyError` too.

### Filter child entities by their parent

Name the parent of a child entity by its link. For `items: list[OrderItem]` on `Order`, the link is `order_id`, whatever the identifier of `Order` is called. When the field sets `via`, take the name from the table in [The name of a link in a query](https://docs.proteanhq.com/dev/reference/fields/association-fields/#link-name-in-a-query).

### Compare two fields with `F`

Wrap a field's name in `F` to compare with that field instead of a literal value:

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

Use `F` with `exact`, `gt`, `gte`, `lt` or `lte` on the memory adapter and SQL databases. `iexact`, `contains`, `startswith` and `endswith` on a text field also take it. `F` takes a field name, and no arithmetic such as `F("a") + 1`. On Elasticsearch it raises `NotImplementedError`.

## Combine conditions with `Q`

Import `Q`:

```
from protean.utils.query import Q
```

Join conditions with `&` to require all of them:

```
# People named "Doe" who are at least 18
people = repository.query.filter(Q(name__contains="Doe") & Q(age__gte=18)).all().items
```

Join them with `|` to match any of them:

```
# People who are under 5 OR over 40
people = repository.query.filter(Q(age__lt=5) | Q(age__gt=40)).all().items
```

Nest them with parentheses:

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

You can pass `Q` objects and keyword arguments together. A record must match all of them:

```
# People in CA who are either named "John Doe" or under age 5
people = (
    repository.query.filter(Q(name="John Doe") | Q(age__lt=5), country="CA").all().items
)
```

### Negate a condition

Put `~` before a `Q` object to drop the records that match it:

```
# Everyone except those in the US
people = repository.query.filter(~Q(country="US")).all().items
```

`~` negates the whole expression that it wraps:

- `~(Q(country="US") | Q(country="CA"))` matches people in neither country.
- `~(Q(country="US") & Q(age__gte=18))` matches everyone except adults in the US. `~Q(country="US", age__gte=18)` means the same.

On every database, `~Q(country="US")` also matches a person with no `country`. Join `Q(country__isnull=False)` with `&` to leave them out. [Negated conditions](https://docs.proteanhq.com/dev/reference/api/queryset/#negated-conditions) states the full rule.

## Reuse criteria

When several places need the same criteria, write a function that returns a `Q` object:

```
# fragment
from protean.utils.query import Q

from datetime import UTC, datetime, timedelta
from decimal import Decimal

type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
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

Combine the functions with `&`, `|` and `~`:

```
# fragment
repo = domain.repository_for(Order)

# Find all overdue orders
overdue = repo.find(overdue_orders())

# Compose: overdue AND high-value
critical = repo.find(overdue_orders(grace_days=3) & high_value_orders(Decimal(5000)))

# Compose: high-value in a specific region
regional = repo.find(high_value_orders() & in_region("US"))

# Negate: orders that are NOT recent
stale = repo.find(~recent_orders(within_days=7))

# Check existence
needs_escalation = repo.exists(overdue_orders() & high_value_orders(Decimal(5000)))
```

Pass them to `filter()` when you need to sort or page:

```
# fragment
results = (
    repo.query.filter(overdue_orders() & in_region("US"))
    .order_by("-total")
    .limit(20)
    .all()
)
```

Call them in a custom repository's methods:

```
# fragment
class OrderRepository(Repository, part_of=Order):
    def critical_orders(self) -> list:
        return self.find(
            overdue_orders(grace_days=3) & high_value_orders(Decimal(5000))
        ).items

    def has_overdue_in_region(self, region: str) -> bool:
        return self.exists(overdue_orders() & in_region(region))
```

### Check the same rule in memory

Start with functions that return a `Q`. Write a [specification](https://martinfowler.com/apsupp/spec.pdf) class only when you also need to test one loaded aggregate against the rule. For example, you query for overdue orders, and an event handler checks whether one order is overdue. Start with a base class:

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

Write one class for each rule:

```
# fragment
class OverdueOrders(Specification):
    def __init__(self, grace_days: int = 0):
        self.grace_period = timedelta(days=grace_days)

    def to_query(self) -> Q:
        deadline = datetime.now(UTC) - self.grace_period
        return Q(status="pending", due_date__lt=deadline)

    def is_satisfied_by(self, entity) -> bool:
        deadline = datetime.now(UTC) - self.grace_period
        return entity.status == "pending" and entity.due_date < deadline


class HighValueOrders(Specification):
    def __init__(self, min_amount: Decimal = Decimal(1000)):
        self.min_amount = min_amount

    def to_query(self) -> Q:
        return Q(total__gte=self.min_amount)

    def is_satisfied_by(self, entity) -> bool:
        return entity.total >= self.min_amount
```

Pass `to_query()` to `find()` to query the database. Call `is_satisfied_by()` to check an aggregate in memory:

```
# fragment
# Database query
critical_orders = OverdueOrders(grace_days=3) & HighValueOrders(
    min_amount=Decimal(5000)
)
results = repo.find(critical_orders.to_query())


# In-memory check (no database hit)
def remind_if_overdue(order):
    if OverdueOrders().is_satisfied_by(order):
        send_reminder(order)
```

## Sort results

Pass a field name to `order_by()`. Put `-` before the name for descending order:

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

Pass a list to sort by several fields:

```
# Sort by country ascending, then age descending
people = repository.query.order_by(["country", "-age"]).all().items
```

[Sort order of empty fields](https://docs.proteanhq.com/dev/reference/adapters/database/#sort-order-of-empty-fields) states where a record with an empty field goes.

## Page through results

A query returns at most 100 records by default. Call `limit()` to set another limit for one query, or pass `None` for no limit:

```
# Limit to 10 records
limited_query = repository.query.limit(10).all()

# Remove limit entirely
unlimited_query = repository.query.limit(None).all()
```

To change the default for every query on an aggregate, set `limit` on the class:

```
# fragment
class Person(Aggregate, limit=50):
    # Queries will return at most 50 records by default
    id: int = field(identifier=True)
    name: str = field(max_length=50)
```

Call `offset()` with `limit()` to fetch one page:

```
def get_page(self, page_number, page_size=10):
    """Get a specific page of results."""
    offset = (page_number - 1) * page_size
    return self.query.offset(offset).limit(page_size).all()
```

Read the page details from the result:

```
result = repository.query.offset(10).limit(10).all()

page = result.page  # Current page number (1-indexed)
page_size = result.page_size  # Number of items per page (alias for limit)
total_pages = result.total_pages  # Total number of pages
has_next = result.has_next  # True if more pages exist beyond the current one
has_prev = result.has_prev  # True if this page has items and is not the first page
```

Call `to_dict()` to get the items and the page details together:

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

The QuerySet has the same page details, and reading one runs the query:

```
In [1]: query = repository.query.filter(country="CA").order_by("age")

In [2]: query.total
Out[2]: 5

In [3]: query.first.name
Out[3]: 'Baby Doe'

In [4]: query.last.name
Out[4]: 'John Doe'
```

### Skip the total

Pass `with_total=False` to `all()` when you need only the items. On a SQL database this saves the second query that counts the matches:

```
# Only the rows are needed, so the separate count query is skipped
youngest = (
    repository.query.filter(country="CA").order_by("age").limit(2).all(with_total=False)
)
items = youngest.items
```

Do not read `total` from that result. On the memory and SQL databases it holds the number of items on the page.

## Count matches

Call `count()` when you need only the number of matches. The database counts them, and Protean builds no aggregates:

```
In [1]: repository.query.filter(country="CA").count()
Out[1]: 5
```

`count()` also works on a query with `only()`.

## Fetch some of the fields

Pass field names to `only()` when you do not need whole aggregates, for example in an export:

```
records = repository.query.filter(country="CA").only("name", "age").all().items
```

You get read-only [`Record`](https://docs.proteanhq.com/dev/reference/api/queryset/#record) objects. Each one holds the fields you named and the identifier:

```
In [1]: record = repository.query.only("name").all().first
In [2]: record.name
Out[2]: 'John Doe'
In [3]: record.id          # the identifier is always fetched
Out[3]: '8c2e...'
In [4]: record["name"]     # item access works too
Out[4]: 'John Doe'
```

Name every field that you read. A field that you did not name raises an error, and so does setting a value:

```
# fragment
record = repository.query.only("name").all().first
record.age          # AttributeError: 'age' was not fetched
record.name = "X"   # NotSupportedError: Records are read-only
```

Leave out `only()` when you call `update()` or `delete()`. Both raise `NotSupportedError` with it.

## Update or delete in bulk

### Update the matches

Load the matches, call a method on each aggregate, and save it with `repository.add()`. The aggregate then checks its invariants and raises its events.

Deprecated in 0.18.0, removed in 0.20.0

`update()` sets fields without calling a method of the aggregate, so the events of the change are never raised. A call emits `RemovedInProtean020Warning`. See the [migration note](https://docs.proteanhq.com/dev/guides/migration/v0-18/#daoupdate-and-querysetupdate-are-deprecated).

Existing code may still call `update()`. It changes at most 100 matches, unless the aggregate sets another `limit`, and returns the number it changed. Call `limit(None)` first to change every match, or up to 10,000 matches on Elasticsearch:

```
count = repository.query.filter(country="CA", age__lt=18).update(country="XX")
```

### Delete the matches

Call `delete()` on a filtered query. It loads each match, deletes it, and returns the number it deleted:

```
count = repository.query.filter(country="XX").delete()
```

One call deletes at most 100 matches, unless the aggregate sets another `limit`. Call `limit(None)` first to delete every match, or up to 10,000 matches on Elasticsearch:

```
# fragment
repository.query.filter(country="CA").limit(None).delete()
```

## Fix stored data that fails a check

A load runs the field checks and the `post` invariants. When you tighten a rule, or a script writes to the database directly, a stored record can break a check. The load then raises `ValidationError`:

```
In [1]: repository.get("1")
ValidationError: {'name': ['String should have at most 50 characters']}
```

1. Find the field in the error. For a `post` invariant, the key is the one that the invariant uses.
1. Write a data migration that corrects every stored row that breaks the rule.
1. Run the migration, then load the aggregate again.

[Rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode) lists the checks that a load runs. For an event-sourced aggregate, see [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md).

## Run a raw query

Use `raw()` when the QuerySet methods cannot express a query. Write the query in the language of the database: SQL on a SQL database, and a JSON string on the memory database:

```
results = repository.query.raw('{"name": "John Doe", "age__gte": 18}')
```

On a SQL database, write a placeholder such as `:name` for each value that a user supplies, and pass the values in a dict as the second argument. QuerySet.raw lists what `raw()` ignores and raises.

Warning

A raw query ties your code to one kind of database.

## Add an index for a frequent query

Declare an index on the aggregate for the fields that a frequent query filters and sorts on:

```
# fragment
from protean import Index


class Customer(Aggregate, indexes=[Index("country", "age", desc=("age",))]):
    country: str | None = field(max_length=2, default=None)
    age: int | None = None
```

This index serves `filter(country="US").order_by("-age")`. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) for the steps, and [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) to choose what to index.

______________________________________________________________________

See also

**Concept overview:** [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): The role of repositories in DDD and how Protean implements the pattern.

**Related guides:**

- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Define custom repositories with domain-named query methods.
- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Save and update aggregates through repositories.
- [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md): Index the fields your queries filter and sort on.
