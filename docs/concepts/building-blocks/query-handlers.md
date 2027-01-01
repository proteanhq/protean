# Query Handlers

Query handlers are the read-side counterpart of command handlers. They process
queries (named, validated read intents) and return results from projections.

Where command handlers mutate state through aggregates, query handlers read
state from projections. This separation is fundamental to CQRS: writes flow
through `domain.process(command)`, reads flow through
`domain.dispatch(query)`.

**Why not query projections directly?** You can, and for simple lookups, `domain.view_for(Projection).get(id)` is
perfectly fine. But as read patterns grow in complexity (filtered searches with
pagination, access control checks, response shaping), you need one place to put
that logic. Scattering it across API controllers mixes infrastructure with
domain concerns. Query handlers give structured reads the same organized
treatment that command handlers give writes: named intents with validated
inputs, routed through the domain to a dedicated handler.

## Facts

### Query handlers are connected to a projection. { data-toc-label="Connected to Projection" }

Query handlers are always associated with a single projection via `part_of`.
This mirrors how command handlers are connected to aggregates, but on the
read side.

### A query handler contains multiple handler methods. { data-toc-label="Handlers" }

Each method in a query handler is decorated with `@read` and handles a
specific query type. A handler can have methods for different queries,
all targeting the same projection.

### Handler methods use `@read`, not `@handle`. { data-toc-label="@read Decorator" }

`@handle` wraps a command or event handler method in a Unit of Work. `@read`
runs the method directly, with no Unit of Work and no transaction, because a
query reads state and should never cause side effects.

### Query handlers always return values. { data-toc-label="Return Values" }

Unlike event handlers (which return nothing) and command handlers (which
optionally return values), query handlers **always** return data. The return
value from the handler method passes through `domain.dispatch()` to the
caller.

```mermaid
sequenceDiagram
  autonumber
  App->>Domain: dispatch(query)
  Domain->>Query Handler: Route to handler method
  Query Handler->>ReadView: view_for(Projection)
  ReadView->>Database: Read query
  Database-->>ReadView: Results
  ReadView-->>Query Handler: Results
  Query Handler-->>App: Return value
```

### Query handlers are synchronous only. { data-toc-label="Synchronous" }

Unlike command and event handlers, query handlers have no async mode, no
stream subscriptions, and no event store involvement. They execute
synchronously and return immediately.

### One handler per query. { data-toc-label="Single Handler" }

Each query can only be handled by one handler method. Command handlers follow
the same constraint. With one handler per query, routing is never ambiguous.
When two handler classes read the same query, `domain.init()` raises
`IncorrectUsageError`, and `protean check` reports the same error.

## Commands and Queries Compared

| Aspect | `domain.process(command)` | `domain.dispatch(query)` |
|--------|---------------------------|--------------------------|
| Side | Write | Read |
| Handler decorator | `@handle` | `@read` |
| Unit of Work | Yes | No |
| Return value | Optional | Always |
| Asynchronous | Supported | No |
| Idempotency key | Supported | No |

## Best Practices

### Keep handlers thin. { data-toc-label="Thin Handlers" }

Query handlers should delegate to ReadView for data access. They should
transform and filter, not compute or aggregate. Complex read logic belongs
in the projection design, not the handler.

### Use ReadView, not repositories. { data-toc-label="Use ReadView" }

Access projection data through `domain.view_for(Projection)` which
returns a read-only facade. The read-only facade enforces CQRS separation and
prevents accidental mutations.

### Validate through query fields. { data-toc-label="Query Validation" }

Use query field constraints (`min_value`, `max_value`, `max_length`,
`choices`) for input validation. A field with no default is required. The query object validates its fields
before reaching the handler.

---

## Next steps

For practical details on defining and using query handlers in Protean, see
the guide:

- [Query Handlers](../../guides/consume-state/query-handlers.md): Define a query
  and its handler, and dispatch the query.

For related concepts:

- [Projections](./projections.md): The read models that query handlers
  operate on.
- [Command Handlers](./command-handlers.md): The write-side counterpart.
