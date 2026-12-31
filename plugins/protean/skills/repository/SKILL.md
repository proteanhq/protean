---
name: repository
description: Define a Protean repository, the persistence abstraction for aggregates in Domain-Driven Design. Repositories provide a collection-oriented interface to load and persist aggregates, hiding database details behind a clean domain API. Protean provides a default repository automatically for every aggregate; custom repositories add domain-specific queries or database-specific optimizations. Use when you need to persist an aggregate, load an aggregate, write a custom repository, add a custom query, override the default repository, connect to a specific database, or implement the repository pattern. Repositories always belong to an aggregate and respect Unit of Work transactional semantics.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
---

# Repository

## Key concepts

Repositories are the **gateway between your domain model and the persistence layer**. In DDD, repositories represent a collection of aggregates: you `add` to the collection and `get` from it, without exposing database internals to the domain.

**Protean provides a default repository for every aggregate automatically.** You only need a custom repository when you want to add custom query methods or database-specific optimizations.

## Basic structure: Default repository (no code needed)

The examples on this page use this aggregate and these commands. The custom
repositories below filter on `status`, `customer_id` and `assignee`, so the
aggregate declares an index led by each of them:

```python
class Order(
    Aggregate,
    indexes=[Index("status"), Index("customer_id"), Index("assignee")],
):
    order_id: str = auto(identifier=True)
    customer_id: str | None = field(max_length=36, default=None)
    status: str = field(max_length=20, default="draft")
    assignee: str | None = field(max_length=80, default=None)
    items: list["LineItem"] = field(default_factory=list)

    def place(self):
        self.status = "placed"

    def cancel(self):
        self.status = "cancelled"


class LineItem(Entity, part_of=Order):
    product_id: str = field(max_length=50)
    quantity: int = 1


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    customer_id: str = field(max_length=36)


class CancelOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
```

No repository class is needed. Protean generates one, and you use it directly. The example below initializes the domain and uses it, after every repository on this page is declared.

## Basic structure: Custom repository

```python
class OrderRepository(Repository, part_of=Order):
    def find_placed_orders(self):
        return self.query.filter(status="placed").all()

    def find_by_customer(self, customer_id):
        return self.query.filter(customer_id=customer_id).all()
```

## Key rules

1. **Repositories always belong to an aggregate**: Specify `part_of` as a class keyword with the aggregate class, `class MyRepo(Repository, part_of=Order)`, or with a string reference, `class MyRepo(Repository, part_of="Order")`. A string resolves at `init`, so the aggregate may be defined after the repository
2. **Default repository is automatic**: Every aggregate gets `add()` and `get()` for free; only write a custom repository when you need custom queries
3. **Persist at the aggregate level**: Repositories save the entire aggregate including enclosed entities and value objects; never persist entities separately
4. **Use `add()` for both create and update**: The repository's `add()` method handles both new and modified aggregates (collection semantics)
5. **Use `get()` to load by identifier**: Loads the aggregate with all its children from the persistence store
6. **Use the query helpers for custom queries**: Inside a custom repository, use `self.query` for filtering, sorting, and paging. `self.find_by()` loads one aggregate by its field values, `self.find()` runs a composable `Q` expression and returns one `ResultSet` page of matches, capped at the aggregate's `limit` (100 by default), with `total` carrying the full count. `self.exists()` returns a bool. Below these helpers sits a private data access object, kept for infrastructure work such as hard deletion and test teardown. [Custom Queries](references/custom-queries.md) names it and says when to use it
7. **Repositories respect Unit of Work**: When inside a UoW (e.g., command handlers), changes commit together at UoW commit, atomically on providers with transactions
8. **Database option controls provider binding**: Use the `database_type` option to lock a repository to a specific database type (default is `"ALL"`)
9. **Children are synced automatically**: Child entities are persisted/removed automatically when the aggregate is added
10. **Custom repos inherit base methods**: Custom repositories still have `add()` and `get()` from `Repository`; only add new methods

## Quick example: Custom repository with queries

Every field a query method filters on needs an index. The identifier field and
any field marked `unique=True` already have one. For any other field, add an
`Index`; without one, `check` reports `UNINDEXED_FILTER_PATH`. Give an indexed `str`
field a `max_length`, or `domain.init()` raises. An `auto()` identifier on the `uuid`
strategy needs none. An index on a `bytes` field makes
`check` report `UNBOUNDED_INDEXED_STRING`:

```python
from decimal import Decimal


class Product(
    Aggregate,
    indexes=[Index("category"), Index("is_active"), Index("price")],
):
    product_id: str = auto(identifier=True)
    name: str = field(max_length=200)
    category: str | None = field(max_length=50, default=None)
    price: Decimal | None = field(precision=19, scale=4, default=None)
    is_active: bool = True

class ProductRepository(Repository, part_of=Product):
    def find_by_category(self, category):
        return self.query.filter(category=category).all()

    def find_active(self):
        return self.query.filter(is_active=True).all()

    def find_affordable(self, max_price):
        return self.query.filter(price__lte=max_price).all()
```

## Counting and null-aware queries

When you only need *how many* rows match, use `count()`. It issues a flat
`COUNT` without materializing entities, so it is cheaper than `len(query.all())`:

```python
class OrderRepository(Repository, part_of=Order):
    def open_count(self) -> int:
        return self.query.filter(status="open").count()
```

Every repository above is declared. Initialize the domain. Then use the default repository:

```python
domain.init()

with domain.domain_context():
    repo = domain.repository_for(Order)
    repo.add(Order(order_id="ORD-001", customer_id="CUST-1"))
    order = repo.get("ORD-001")
```

Filter on whether a field is set with the `isnull` lookup:

```python
# fragment
# Orders with no assignee (assignee IS NULL)
self.query.filter(assignee__isnull=True).all().items
# Orders that have an assignee (assignee IS NOT NULL)
self.query.filter(assignee__isnull=False).all().items
```

When you need the page of items but not the total match count, pass
`with_total=False` so the adapter can skip the separate count round-trip:

```python
# fragment
items = self.query.filter(status="open").all(with_total=False).items
```

## Common mistakes

### Persisting child entities separately

```python
# fragment
# Wrong! Never persist entities directly
class LineItemRepository(Repository, part_of=LineItem):  # LineItem is an entity, not an aggregate
    pass
```

Instead: Persist at the aggregate level; child entities are synced automatically (Key rule 9).

### Wrapping repository calls in manual UnitOfWork inside handlers

```python
# fragment
@handle(PlaceOrder)
def handle_place_order(self, command):
    with UnitOfWork():  # Unnecessary! Handler has implicit UoW
        order = Order(order_id=command.order_id, customer_id=command.customer_id)
        domain.repository_for(Order).add(order)
```

Instead: Let the handler's own Unit of Work do it. A Unit of Work started inside
another one of the same domain joins it, so the inner `with UnitOfWork()` opens no transaction of its
own: its commit and rollback defer to the handler's.

## Detailed references

### Core Concepts
- [Default Repository](references/default-repository.md): How Protean auto-generates repositories
- [Custom Queries](references/custom-queries.md): Writing domain-specific query methods
- [Database-Specific Repositories](references/database-specific.md): Binding repositories to specific databases
- [Unit of Work Integration](references/unit-of-work.md): Transactional semantics and UoW
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete Examples
- [Default Repository](assets/repository_default/domain.py): Using the auto-generated repository
- [Custom Repository](assets/repository_custom/domain.py): Custom repository with domain-specific queries
- [Repository with Children](assets/repository_with_children/domain.py): Persisting aggregates with child entities
- [Database-Specific Repository](assets/repository_with_database/domain.py): Per-database repository binding
- [Repository with Unit of Work](assets/repository_with_uow/domain.py): Explicit UoW usage outside handlers
- [Counting and Null-Aware Queries](assets/repository_counting_and_nulls/domain.py): `count()`, `all(with_total=False)`, and the `isnull` lookup

### Related Skills
- `aggregate`: Repositories persist aggregates
- `command-handler`: Command handlers use repositories to load and persist aggregates
- `event-handler`: Event handlers load and persist their own aggregate through its repository
- `entity`: Entities enclosed within aggregates are persisted automatically via repositories

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
