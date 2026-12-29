---
name: query-handler
description: 'Define a Protean query handler, a class that answers queries by reading from projections and returning results. Query handlers are the read-side counterpart to command handlers: they use the @read decorator (not @handle), are dispatched via domain.dispatch(), and RETURN values. They run with no Unit of Work and no side effects. A handler is associated with a projection via part_of and reads through current_domain.view_for(Projection). Use when you need to answer a query, implement the read side of CQRS, return data from a projection, wire a query to a result, or when the user asks to "create a query handler", "handle a query", "answer a read request", or "return data for a query". Each handler method is decorated with @read(QueryClass).'
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - QUERY_HANDLER_WITHOUT_QUERY
---

# Query Handler

A query handler answers queries: it receives a query DTO, reads from a projection, and **returns** the result. It is the read-side mirror of a command handler, but it uses `@read` instead of `@handle`, runs no Unit of Work, and always returns a value.

## Basic structure

```python
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import field

domain = Domain()

class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    status: str | None = field(max_length=20, default=None)

class GetOrderById(Query, part_of="OrderSummary"):
    order_id: str

class OrderQueryHandler(QueryHandler, part_of="OrderSummary"):
    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById):
        return current_domain.view_for(OrderSummary).get(query.order_id)
```

## Key rules

1. **part_of is the projection**: Associate the handler with the projection it reads: `class MyHandler(QueryHandler, part_of="OrderSummary")` (the read model, not an aggregate)
2. **Use the `@read` decorator**: Each method is decorated `@read(QueryClass)` (the read-side counterpart to `@handle`); import it: `from protean import read`
3. **Handlers RETURN values**: A query handler always returns its result, unlike an event handler, which never returns a value to a caller; a command handler only returns one when processed synchronously. `domain.dispatch(query)` hands the query handler's result back to the caller
4. **One method per query**: Each query type is answered by exactly one `@read` method
5. **Method signature is `(self, query)`**: The dispatched query instance is passed in
6. **No Unit of Work, no side effects**: Reads are stateless; never mutate state or persist from a query handler
7. **Read through `view_for`**: Use `current_domain.view_for(Projection)` to get a read-only query interface: `.get(id)`, `.query.filter(...).all()`, `.count()`, `.exists(id)`
8. **Dispatch with `domain.dispatch(query)`**: This routes the query to its handler and returns the result (synchronous)

## Quick example: Multiple queries

```python
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import field

domain = Domain()

class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    status: str | None = field(max_length=20, default=None)

class GetOrderById(Query, part_of="OrderSummary"):
    order_id: str

class ListOrdersByStatus(Query, part_of="OrderSummary"):
    status: str = field(max_length=20)

class OrderQueryHandler(QueryHandler, part_of="OrderSummary"):
    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById):
        return current_domain.view_for(OrderSummary).get(query.order_id)

    @read(ListOrdersByStatus)
    def list_by_status(self, query: ListOrdersByStatus):
        view = current_domain.view_for(OrderSummary)
        return view.query.filter(status=query.status).all().items
```

## Dispatching queries and reading through view_for

`domain.dispatch(query)` routes a query to its handler and returns the handler's result. Dispatch is synchronous.

`current_domain.view_for(Projection)` returns a read-only interface: `.get(id)`, `.query.filter(...).all()`, `.count()`, `.exists(id)`.

```python
domain.init()

with domain.domain_context():
    domain.repository_for(OrderSummary).add(
        OrderSummary(order_id="ORD-1", status="placed")
    )

    # Returns the handler's return value directly (synchronous)
    order = domain.dispatch(GetOrderById(order_id="ORD-1"))
    placed = domain.dispatch(ListOrdersByStatus(status="placed"))

    view = current_domain.view_for(OrderSummary)
    view.get("ORD-1")                                  # single record by id
    view.query.filter(status="placed").all().items     # filtered list
    view.query.filter(status="placed").count()         # flat count
    view.exists("ORD-1")                               # is there a record with this id?
```

## Common mistakes

### Query handler with no query to serve

A projection with a query handler but no `Query` subclass with `part_of=...` registered for it has a read path nothing can invoke. `check` reports this as `QUERY_HANDLER_WITHOUT_QUERY`. Register a query for the handler to serve, or remove the query handler if the projection needs no read path.

## Detailed references

- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete examples

- [Simple Query Handler](assets/query_handler_simple/domain.py): Projection, queries, handler, dispatch

### Related skills

- `query`: The read-intent DTO a handler answers
- `projection`: The read model the handler reads from
- `projector`: Populates the projection from domain events
- `command-handler`: The write-side counterpart (uses `@handle`, runs a UoW)

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
