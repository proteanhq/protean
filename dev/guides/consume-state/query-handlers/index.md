# Query Handlers

CQRS ES

Queries carry read intent, and query handlers process them. They receive a query, access the right projection through a ReadView, and return the result. Query handlers do on the read side what command handlers do on the write side, and they complete the CQRS pipeline.

For background on how query handlers complete the CQRS read pipeline, see [Query Handlers concept](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md).

## Defining Queries

A query is an immutable DTO representing a read intent. It is a class that subclasses `Query`, and it must be associated with a projection via `part_of`:

```
class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    customer_name = String(max_length=100)
    status = String(max_length=20)
    total_amount = Float()


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)
    status = String()
    page = Integer(default=1)
    page_size = Integer(default=20)
```

Queries are immutable once created, attempting to modify a field after construction raises `IncorrectUsageError`. An in-place change to a list, dict or set field value raises the same error. [Container fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) states which nested values refuse changes. Fields support the same validation constraints as other domain elements (`required`, `max_length`, `min_value`, `max_value`, `choices`). Invalid inputs raise `ValidationError` at construction time, before the query reaches the handler.

### Query Naming Conventions

Name queries with the intent they represent, typically starting with `Get`, `Find`, `List`, or `Search`:

| Pattern                   | Example               | Use when                                   |
| ------------------------- | --------------------- | ------------------------------------------ |
| `Get<Entity>By<Criteria>` | `GetOrdersByCustomer` | Filtered lookup returning multiple results |
| `Get<Entity>ById`         | `GetOrderById`        | Single-record lookup by identifier         |
| `List<Entity>`            | `ListActiveProducts`  | Listing with optional filters              |
| `Search<Entity>`          | `SearchOrders`        | Full-text or complex multi-field search    |

### Class Keywords

The [`Query`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#query) reference lists each class keyword it accepts.

## Defining a Query Handler

A query handler is a class that subclasses `QueryHandler`:

```
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import Float, Identifier, Integer, String

domain = Domain(name="Orders")


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    customer_name = String(max_length=100)
    status = String(max_length=20)
    total_amount = Float()


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)
    status = String()
    page = Integer(default=1)
    page_size = Integer(default=20)




class GetOrderById(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        view = current_domain.view_for(OrderSummary)
        results = view.query.filter(customer_id=query.customer_id)
        if query.status:
            results = results.filter(status=query.status)
        return results.all()

    @read(GetOrderById)
    def get_by_id(self, query):
        view = current_domain.view_for(OrderSummary)
        return view.get(query.order_id)
```

### The `@read` Decorator

The `@read` decorator marks methods as query handlers. It accepts a single argument, the query class to handle:

```
# fragment
@read(GetOrdersByCustomer)
def get_by_customer(self, query):
    ...
```

Unlike `@handle`, the `@read` decorator:

- Does **not** wrap execution in a UnitOfWork
- Does **not** accept `start`, `correlate`, or `end` parameters
- Is intended exclusively for query handlers

## Dispatching Queries

Dispatch queries with `domain.dispatch()`:

```
domain.init()

with domain.domain_context():
    # Records a projector has already written
    repo = domain.repository_for(OrderSummary)
    for order_id, status in (("order-1", "shipped"), ("order-2", "pending")):
        repo.add(
            OrderSummary(
                order_id=order_id,
                customer_id="cust-123",
                customer_name="Ann",
                status=status,
                total_amount=42.0,
            )
        )

    # From an API endpoint or application layer
    result = domain.dispatch(
        GetOrdersByCustomer(customer_id="cust-123", status="shipped")
    )
```

`domain.dispatch()` resolves the registered query handler, invokes the correct method, and returns the result directly.

### Typing the dispatch result

By default `domain.dispatch()` returns `Any`. A query can declare the type its handler returns by subscripting `Query`, and then `dispatch` resolves to that type at the call site:

```
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import Float, Identifier, String

domain = Domain(name="Orders")


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    total_amount = Float()


class GetOrderById(Query[OrderSummary], Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById) -> OrderSummary:
        return current_domain.view_for(OrderSummary).get(query.order_id)


domain.init()

with domain.domain_context():
    domain.repository_for(OrderSummary).add(
        OrderSummary(order_id="order-1", status="shipped", total_amount=42.0)
    )

    order = domain.dispatch(GetOrderById(order_id="order-1"))
    # order is typed as OrderSummary, not Any
```

The result type must match what the handler returns; the query declares it once, next to its fields. This is plain typing, so it works under both mypy and pyright with no plugin. Declaring the result type is optional: a query that does not subscript `Query` keeps dispatching to `Any`, and runtime behavior is identical either way. See the decision record on typed query dispatch, [ADR-0043](https://docs.proteanhq.com/dev/adr/0043-typed-query-dispatch/index.md).

### Comparison with `domain.process()`

| Aspect      | `domain.process(command)` | `domain.dispatch(query)` |
| ----------- | ------------------------- | ------------------------ |
| Side        | Write                     | Read                     |
| UoW         | Yes                       | No                       |
| Returns     | Optional                  | Always                   |
| Async       | Supported                 | No (synchronous only)    |
| Idempotency | Supported                 | Not needed               |

## Workflow

1. **Application dispatches query**: The API layer creates a query object and calls `domain.dispatch()`.
1. **Domain routes to handler**: The domain resolves the registered query handler and calls the matching `@read`-decorated method.
1. **Handler accesses ReadView**: The handler method uses `domain.view_for()` to get a read-only facade over the projection.
1. **Results returned**: The handler returns results, which pass through `domain.dispatch()` back to the caller.

## Three Levels of Read Access

Protean provides three levels of read access to projections:

| Level        | Entry point                         | When to use                                                 |
| ------------ | ----------------------------------- | ----------------------------------------------------------- |
| **Pipeline** | `domain.dispatch(query)`            | Named queries with validation and structured read logic     |
| **Facade**   | `domain.view_for(Projection)`       | Read-only projection access without handler ceremony        |
| **Raw**      | `domain.connection_for(Projection)` | Technology-specific queries (SQL, Elasticsearch DSL, Redis) |

Query handlers operate at Level 1, the most structured approach. Use `domain.view_for(Projection)` (Level 2) for read-only lookups that don't need a handler. It returns a `ReadView`, and `view.query` gives you a chainable `ReadOnlyQuerySet` (a `QuerySet` subclass whose `update()`/`delete()` raise `NotSupportedError`). Use `domain.connection_for(Projection)` (Level 3) when you need the raw database or cache client for technology-specific queries.

To *write* to a projection (inside a projector), use `domain.repository_for(Projection)`. That is the write path, not a read level.

## Error Handling

`domain.dispatch()` raises `IncorrectUsageError` when:

- The argument is not a query instance
- The query class is not registered in the domain
- No query handler is registered for the query

`domain.init()` raises `IncorrectUsageError` earlier, before any dispatch, when two query handler classes read the same query. A query has at most one handler.

Within handler methods, common runtime errors include:

| Exception             | When it occurs                                                                       |
| --------------------- | ------------------------------------------------------------------------------------ |
| `ValidationError`     | Query field validation fails at construction (missing required field, invalid value) |
| `ObjectNotFoundError` | `view.get(identifier)` finds no matching record                                      |
| `NotSupportedError`   | `view.query` or `view.find_by()` called on a cache-backed projection                 |

```
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError

with domain.domain_context():
    try:
        result = domain.dispatch(GetOrderById(order_id="nonexistent"))
    except ObjectNotFoundError:
        # No projection record with this identifier
        ...
    except IncorrectUsageError:
        # Handle missing handler or unregistered query
        ...
```

### `@handle` vs. `@read`

Both decorators route messages to handler methods, but they serve different sides of CQRS:

| Aspect       | `@handle`                                                                      | `@read`                       |
| ------------ | ------------------------------------------------------------------------------ | ----------------------------- |
| Used in      | Command handlers, event handlers, process managers                             | Query handlers only           |
| UoW wrapping | Yes, rolls back on error                                                       | No, read-only, no transaction |
| Side effects | Expected (persist aggregates, raise events)                                    | None, reads only              |
| Parameters   | `start`, `correlate`, `end` in process managers only, to control the lifecycle | None beyond the query class   |

Using `@handle` on a query-handler method is **not permitted**, `domain.init()` raises `IncorrectUsageError` (naming `@read`), because a query handler must be a stateless read with no UnitOfWork. Use `@read` for every query-handler method.

______________________________________________________________________

See also

**Concept overview:** [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md): How query handlers process read intents in CQRS.

**Related guides:**

- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): The read models that query handlers operate on.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): The write-side consumer counterpart.
