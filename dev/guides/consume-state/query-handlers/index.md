# Query Handlers

CQRS ES

Here is how to define a [query](https://docs.proteanhq.com/dev/concepts/building-blocks/queries/index.md), write the class that answers it from a [projection](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md), and send it. To learn when to use a query handler, see [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md).

## Define a query

Subclass `Query`, and name the projection in `part_of`. Add a field for each parameter of the read:

```
class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str
    status: str | None = None
    page: int = 1
    page_size: int = 20
```

Give a parameter a default to make it optional. Set a constraint such as `max_length` or `choices` to check a value before the query reaches its handler. [Queries are named for what they return](https://docs.proteanhq.com/dev/concepts/building-blocks/queries/#queries-are-named-for-what-they-return) lists name patterns.

The Query reference lists every class keyword.

## Define a query handler

Subclass `QueryHandler`, and name the same projection in `part_of`. Write one method for each query, and decorate it with `@read`. Read through `current_domain.view_for()`, and return the result:

```
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import auto, field

domain = Domain(name="Orders")


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str
    status: str | None = None
    page: int = 1
    page_size: int = 20




class GetOrderById(Query, part_of=OrderSummary):
    order_id: str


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

Use `@read` on every method. `@handle` on a query handler makes `domain.init()` raise `IncorrectUsageError`. Two query handlers that read the same query raise it too.

The QueryHandler reference lists every class keyword. To read a projection without a query, see [Choose an entry point for the read](https://docs.proteanhq.com/dev/guides/consume-state/projections/#three-levels-of-read-access).

## Dispatch a query

Pass the query to `domain.dispatch()`. It returns what the handler method returns:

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

### Declare the result type

Put the type that the handler returns in square brackets after `Query`. A type checker then knows the type of the result:

```
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import auto, field

domain = Domain(name="Orders")


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrderById(Query[OrderSummary], Query, part_of=OrderSummary):
    order_id: str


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

Protean does not compare the declared type with the value the handler returns. Without a declared type, the type checker sees `Any`.

## Handle an error

Catch the exception around `domain.dispatch()`. The exception of the handler method reaches that call:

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

A query with an invalid value raises `ValidationError` when you create it, before the dispatch. The Domain.dispatch reference and the ReadView reference list the other exceptions.

______________________________________________________________________

See also

**Concept overview:** [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md): How query handlers process read intents in CQRS.

**Related guides:**

- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): The read models that query handlers operate on.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): The write-side consumer counterpart.
