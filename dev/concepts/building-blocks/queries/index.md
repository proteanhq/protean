# Queries

A query is an immutable, validated **read intent**, a named request for data on the read side of CQRS. Where a command expresses intent to *change* state, a query expresses intent to *read* it.

Queries are the input to query handlers. A query carries the parameters a read needs (an identifier, a filter, a page number); the handler answers it from a projection and returns the result. Queries flow through `domain.dispatch(query)`, mirroring how commands flow through `domain.process(command)`.

## Facts

### Queries target a projection.

A query is associated with a projection (a read model) via `part_of`, not with an aggregate. A query therefore belongs to the read side, because it describes a read against the denormalized views that projectors maintain.

### Queries are immutable.

Once constructed, a query's fields cannot be changed, assigning to a field raises `IncorrectUsageError`. A change inside a list, dict or set field raises the same error. [Container fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) states which nested values refuse a change. To issue a different read, build a new query.

### Queries are validated at construction.

Field constraints (required fields, `min_value`, `max_value`, `choices`, and so on) are enforced when the query is created, before it reaches a handler. An invalid query raises `ValidationError` immediately.

### Queries carry only basic data.

A query holds simple field types (and value objects). The parameters of a read. It cannot contain entities or aggregates.

### Queries are named for what they return.

Commands are imperative (`PlaceOrder`); queries are named for their result (`GetOrderById`, `SearchOrders`, `ListActiveCustomers`).

| Pattern                   | Example               | Use it for                               |
| ------------------------- | --------------------- | ---------------------------------------- |
| `Get<Entity>ById`         | `GetOrderById`        | One record by its identifier             |
| `Get<Entity>By<Criteria>` | `GetOrdersByCustomer` | The records that match a filter          |
| `List<Entity>`            | `ListActiveProducts`  | A list with optional filters             |
| `Search<Entity>`          | `SearchOrders`        | A search over the text or several fields |

### Queries are lightweight.

Unlike commands and events, queries carry no metadata, stream, or event-store concerns. They are plain read-intent DTOs, dispatched synchronously and answered immediately.

### A query can declare its result type.

A query may state the type its handler returns by subscripting the base: `class GetOrderById(Query[OrderSummary])`. `domain.dispatch(query)` then resolves to that type at the call site instead of `Any`, checked by both mypy and pyright. Declaring the result type is optional and changes nothing at runtime.

## Best Practices

### Keep queries to read parameters.

A query is a parameter object and holds no behavior. It should not read from repositories or compute results. That is the query handler's job.

### Model one query per read shape.

Prefer distinct queries (`GetOrderById`, `SearchOrders`) over a single parameter-heavy query with many optional fields. Named reads are clearer and validate more precisely.

______________________________________________________________________

## Next steps

For practical details on defining queries and answering them, see the guide:

- [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md): Define a query and its handler, and dispatch the query.

For related concepts:

- [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md): The read-side handlers that answer queries.
- [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): The read models queries target.
- [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md): The write-side counterpart (intent to change state).
