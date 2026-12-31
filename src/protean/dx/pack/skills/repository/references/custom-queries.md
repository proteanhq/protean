# Custom Queries

Custom repositories extend the default repository with domain-specific query methods. These methods encapsulate database interactions behind meaningful domain names.

## Overview

While the default repository provides `add()` and `get()`, real applications need richer queries: finding orders by status, searching products by category, looking up users by email, etc. Custom repositories are the place for these domain-specific queries.

In DDD, repositories serve as the boundary between the domain model and the persistence layer. All database-specific logic (SQL, NoSQL queries, index usage, performance optimizations) is encapsulated inside repository methods.

## Code

The complete implementation is in [assets/repository_custom/domain.py](../assets/repository_custom/domain.py).

Key highlights:
- Custom repository declared as `class MyRepo(Repository, part_of=Aggregate)`
- Query methods use the public helpers `self.query`, `self.find_by()`, `self.find()`, and `self.exists()`
- `self.query.filter()` for building queries
- Methods return domain objects, not raw database records

## The query interface

Inside a custom repository, `self.query` returns a `QuerySet` for fluent filtering, ordering, and pagination. Use `self.find_by()` to load a single aggregate, `self.find()` to run a composable `Q` expression, and `self.exists()` to test whether a match exists. `self._dao` remains available as an internal escape hatch for infrastructure work (hard deletion, test teardown), so reach for the public helpers in routine domain queries.

### Basic Filtering

The examples on this page use these aggregates. Each field a query method filters on has an index led by it, and each indexed `str` field has a `max_length`, so `check` reports no `UNINDEXED_FILTER_PATH` or `UNBOUNDED_INDEXED_STRING`:

```python
from decimal import Decimal


class Product(
    Aggregate,
    indexes=[Index("category"), Index("is_active"), Index("price")],
):
    product_id: str = auto(identifier=True)
    name: str = field(max_length=200)
    category: str = field(max_length=50)
    price: Decimal = field(precision=19, scale=4)
    is_active: bool = True


class User(Aggregate, indexes=[Index("email", unique=True)]):
    user_id: str = auto(identifier=True)
    email: str = field(max_length=254)


class Report(Aggregate):
    report_id: str = auto(identifier=True)
    report_type: str | None = field(max_length=50, default=None)
    total_value: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

A custom repository filters through `self.query`:

```python
class ProductRepository(Repository, part_of=Product):
    def find_by_category(self, category):
        return self.query.filter(category=category).all()
```

### Filter Operators

The query interface supports Django-style lookups:

| Operator | Example | SQL Equivalent |
|----------|---------|----------------|
| `exact` (default) | `filter(name="Widget")` | `WHERE name = 'Widget'` |
| `__lt` | `filter(price__lt=100)` | `WHERE price < 100` |
| `__lte` | `filter(price__lte=100)` | `WHERE price <= 100` |
| `__gt` | `filter(price__gt=50)` | `WHERE price > 50` |
| `__gte` | `filter(price__gte=50)` | `WHERE price >= 50` |
| `__in` | `filter(status__in=["active", "pending"])` | `WHERE status IN (...)` |
| `__contains` | `filter(name__contains="widget")` | `WHERE name LIKE '%widget%'` |

### Chaining Filters

```python
def find_active_electronics(self):
    return (
        self.query
        .filter(category="electronics")
        .filter(is_active=True)
        .all()
    )
```

### Ordering

```python
def find_cheapest(self, limit=10):
    return (
        self.query
        .order_by("price")
        .limit(limit)
        .all()
    )
```

### Finding Single Objects

```python
def find_by_email(self, email):
    """Find a user by email. Raises ObjectNotFoundError if not found."""
    return self.find_by(email=email)
```

`find_by()` raises `ObjectNotFoundError` if no record matches and `TooManyObjectsError` if multiple records match.

## Raw Queries

For a database-specific filter that still returns whole aggregates, use `self.query.raw()`. It hydrates every row it gets back into a full aggregate, so the query has to select whole rows. Name the table that the aggregate's database model sets with `schema_name`. With no model, the table is the underscored class name (`report` for `Report`):

```python
class ReportRepository(Repository, part_of=Report):
    def find_high_value(self):
        """Use a raw query for a filter the query interface cannot express."""
        return self.query.raw(
            "SELECT * FROM report WHERE total_value > 10000"
        )
```

A result that cannot become an aggregate, such as an aggregation or a two-column summary, needs the provider-level `raw()` instead. It hands back the rows as the database returned them. Look the provider up through the aggregate's own `meta_.database`, so the query runs against the database the repository is wired to:

```python
from protean import Aggregate, Repository, current_domain

class ReportRepository(Repository, part_of=Report):
    def find_summary_stats(self):
        """Aggregate in the database and read the rows back as they come."""
        return current_domain.databases[Report.meta_.database].raw(
            "SELECT report_type, SUM(total_value) FROM report GROUP BY report_type"
        )
```

## Custom Repositories Still Have Base Methods

Both kinds of method work on the same repository object:

```python
domain.init()

with domain.domain_context():
    product = Product(
        product_id="PROD-001", name="Dune", category="books", price=9.99
    )
    repo = domain.repository_for(Product)
    repo.add(product)              # Inherited from Repository
    repo.get("PROD-001")           # Inherited from Repository
    repo.find_by_category("books") # Custom method
```

## Related
- [Default Repository](./default-repository.md): The auto-generated repository
- [Database-Specific Repositories](./database-specific.md): Per-database query optimizations
- [Anti-patterns](./anti-patterns.md): Common mistakes with custom queries
