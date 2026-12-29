---
name: query
description: Define a Protean query, an immutable DTO representing a read intent against a projection (read model). Queries carry the parameters needed to fetch data on the read side of CQRS and are answered by query handlers via domain.dispatch(). Queries are associated with a projection (not an aggregate) and are named for what they fetch (GetOrderById, SearchOrders, ListActiveUsers). Use when you need to define a read request, model a query parameter object, build the read side of CQRS, or when the user asks to "create a query", "define a query", "add a read query", "fetch data by criteria", or "query a projection". Queries are immutable, validated at construction, and contain only basic field types.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
---

# Query

A query is an immutable DTO that carries a **read intent**: the parameters needed to fetch data from a projection. Queries are the read-side counterpart to commands: a command asks to *change* state, a query asks to *read* it.

## Basic structure

A query is a class that subclasses `Query`, with `part_of` as a class keyword: `class MyQuery(Query, part_of="<Projection>")`.

```python
from protean import Domain, Projection, Query
from protean.fields import field

domain = Domain()

class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)

class GetOrderById(Query, part_of="OrderSummary"):
    order_id: str
```

## Key rules

1. **Queries are associated with a projection**: Specify `part_of` with the projection (read model) the query targets, not an aggregate: `class MyQuery(Query, part_of="OrderSummary")`
2. **Queries carry read intent**: They describe what to fetch, named for the result: `GetOrderById`, `SearchOrders`, `ListActiveUsers` (not imperative like commands)
3. **Queries are immutable**: Setting a field after construction raises `IncorrectUsageError`; create a new instance instead
4. **Validated at construction**: Missing/invalid fields raise `ValidationError` immediately, before dispatch
5. **Simple types and value objects only**: A query holds no entity and no aggregate
6. **Queries are answered by query handlers**: Define a `query_handler` and dispatch with `domain.dispatch(query)` (see the `query-handler` skill)
7. **Queries have no side effects**: Dispatch never mutates state or runs a Unit of Work; reads are stateless
8. **Lightweight DTOs**: Unlike commands/events, queries carry no metadata, stream, or event-store concerns

## Fields and options

| Field/Option | Purpose | Required |
|--------------|---------|----------|
| `part_of` | Associate the query with a projection | Yes (unless abstract) |
| `abstract` | Mark as an abstract base query | No |

### Supported field types

Annotate a field with a type such as these:

| Data | Annotation |
|------|------------|
| Text | `str` |
| Numbers | `int`, `float`, `Decimal` |
| True or false | `bool` |
| Dates and times | `date`, `datetime`, `time`, `timedelta` |
| Binary data | `bytes` |
| A UUID | `UUID` |
| One of a fixed set | An `Enum` class |
| A collection | `list[str]`, `set[str]`, `dict[str, Any]` |
| A value object, or a list of them | `Money`, `list[Money]` |

## Quick example

```python
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import field

domain = Domain()

class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)

class SearchOrders(Query, part_of="OrderSummary"):
    status: str | None = field(max_length=20, default=None)
    page: int = field(min_value=1, default=1)
    page_size: int = field(min_value=1, default=20)

class OrderSummaryQueryHandler(QueryHandler, part_of="OrderSummary"):
    @read(SearchOrders)
    def search(self, query: SearchOrders):
        view = current_domain.view_for(OrderSummary)
        return (
            view.query.filter(status=query.status)
            .order_by("order_id")
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
            .all()
            .items
        )

domain.init()

with domain.domain_context():
    repo = domain.repository_for(OrderSummary)
    repo.add(OrderSummary(order_id="ORD-001", customer_name="Ada", status="placed"))
    repo.add(OrderSummary(order_id="ORD-002", customer_name="Bo", status="shipped"))
    repo.add(OrderSummary(order_id="ORD-003", customer_name="Cy", status="placed"))

    # Construct (validated, immutable); dispatch returns the handler's result
    query = SearchOrders(status="placed")
    result = domain.dispatch(query)
    assert [summary.order_id for summary in result] == ["ORD-001", "ORD-003"]

    page_two = domain.dispatch(SearchOrders(status="placed", page=2, page_size=1))
    assert [summary.order_id for summary in page_two] == ["ORD-003"]
```

## Detailed references

- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete examples

- [Simple Query](assets/query_simple/domain.py): Queries against a projection
- [Query Validation](assets/query_validation/domain.py): Field validation and immutability

### Related skills

- `query-handler`: Answers queries via `@read` and `domain.dispatch()`
- `projection`: The read model a query targets
- `command`: The write-side counterpart (intent to change state)
- `projector`: Populates the projection that queries read from

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
