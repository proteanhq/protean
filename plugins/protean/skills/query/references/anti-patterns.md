# Query Anti-Patterns

The examples on this page read from an `OrderSummary` projection through a
`SearchOrders` query:

```python
from decimal import Decimal


class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    status: str | None = field(max_length=20, default=None)
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))


class SearchOrders(Query, part_of="OrderSummary"):
    status: str | None = field(max_length=20, default=None)
    min_total: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

## Targeting an aggregate instead of a projection

Queries belong to the **read** side. Their `part_of` is a projection, never an
aggregate.

```python
# fragment
# WRONG: querying the write model
class GetOrderById(Query, part_of="Order"):
    order_id: str
```

`domain.init()` rejects it. A query's `part_of` resolves only against
projections, so the aggregate name is left unresolved and init raises
`ConfigurationError`: ``Unresolved references in domain ...: `GetOrderById`
references `Order` via part_of``.

If no projection exists for the read you need, define one with the
`projection` and `projector` skills.

## Putting logic in the query

A query is a parameter object, not a place for behavior. It should not reach into
repositories, run filters, or compute results. That is the query handler's job.

```python
# fragment
# WRONG: query does the work
class GetOrderById(Query, part_of="OrderSummary"):
    order_id: str

    def execute(self):  # No! Logic belongs in the handler
        return current_domain.view_for(OrderSummary).get(self.order_id)
```

Keep the query a pure DTO; dispatch it to a handler with `domain.dispatch()`.

## Entities and aggregates in a query

Queries take simple types and value objects only. An annotation that names an
entity or an aggregate raises `IncorrectUsageError` when the class statement
runs. A quoted name that is not defined yet raises the same error at
`domain.init()`: `` Field `lines` of `SearchOrders` names the entity `OrderLine`.
A query holds no entity or aggregate. ``

```python
# fragment
# WRONG
class SearchOrders(Query, part_of="OrderSummary"):
    lines: list["OrderLine"] = field(default_factory=list)
```
