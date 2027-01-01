# Command Handlers

When a [command](./commands.md) arrives, something needs to orchestrate the
response: load the right aggregate, invoke the domain method, persist the
result, and handle errors. If the API controller did this orchestration, the
controller would mix domain logic into infrastructure code. If the aggregate
did this orchestration, the aggregate would need to know about persistence.

Command handlers solve this by acting as thin orchestrators. They receive a
command, coordinate the necessary steps, and delegate all business logic to the
aggregate. The handler itself contains no business rules.

## Facts

### Command handlers are connected to an aggregate. { data-toc-label="Connected to Aggregate" }

Command handlers are always connected to a single aggregate. One command handler
per aggregate is the norm, with all aggregate commands handled within it.

### A Command handler contains multiple handlers. { data-toc-label="Handlers" }

Each method in a command handler is connected to one specific command and
processes that command. A command has one handler method in the whole domain.
`domain.process()` finds that method from the type of the command.

### Command handlers read the command stream of their aggregate. { #stream-category data-toc-label="Command Stream" }

A command is stored in the command stream of its aggregate. For an `Order`
aggregate with the stream category `order`, the server's command subscription
reads the `order:command` category. An
[event handler](./event-handlers.md) can read another category. A command handler
always reads the one of the aggregate in `part_of`, so each command reaches the
one handler of its aggregate.
[Stream Categories](../async-processing/stream-categories.md#commands) shows the
name of a command stream.

### Handlers are single-purpose. { data-toc-label="Single-Purpose" }

Each handler method is responsible for handling a single type of command. With
one command type per method, the command handling logic stays focused and
manageable.

### Handlers should deal only with the associated aggregate. { data-toc-label="Single Aggregate" }

Methods in a command handler should only deal with managing the lifecycle of
the aggregate associated with it. Any state change beyond an aggregate's
boundary should be performed by eventual consistency mechanisms, like raising
an [event](./events.md) and consuming it in the
[event handler](./event-handlers.md) of the other aggregate.

### Command handlers invoke domain logic. { data-toc-label="Invoke Domain Logic" }

Command handlers do not contain business logic themselves. Instead, they invoke
methods on [aggregates](./aggregates.md) or
[domain services](./domain-services.md) to perform the necessary actions.

### Command handlers coordinate actions. { data-toc-label="Coordinate Actions" }

Command handlers coordinate multiple actions related to each command.
Primarily, a command handler hydrates (fetches) the aggregate, invokes methods
that change its state and persists the changes through a
[repository](./repositories.md).

`domain.process()` stores a command in the event store before its handler runs, so
the command stays on record when the handler fails:

```mermaid
sequenceDiagram
  autonumber
  App->>Domain: domain.process(command)
  Domain->>Event Store: Store command
  Domain->>Command Handler: Dispatch command
  Command Handler->>Command Handler: Extract data and load aggregate
  Command Handler->>Aggregate: Invoke method
  Aggregate->>Aggregate: Check invariants and change state
  Aggregate-->>Command Handler: Done
  Command Handler->>Command Handler: Save aggregate in the Unit of Work
```

Inside a Unit of Work, a SQL event store that shares the `default` database holds the
command until the commit. A rollback then discards the command.

### Command handlers can return values. { data-toc-label="Return Values" }

When processed synchronously, command handlers can return values to the caller. This
is useful for scenarios like authentication where you need to return a token, or when
you need to return the ID of a newly created resource.

A single event can have multiple [event handlers](./event-handlers.md), and
they don't return values. A command, by contrast, has only one handler, so that
handler can pass its return value back to the caller. This is consistent with
the command pattern, where a command represents an intent to perform an action
and may need to provide immediate feedback.

The server ignores the return value of a command that it handles later. The caller has
already received the position of the command in the event store, or `None` when the
store holds the command until a Unit of Work commits.

### Handler methods are enclosed in Unit of Work context. { data-toc-label="Unit of Work"}

Each handler method is automatically enclosed within a Unit of Work context.
This means that all interactions with the infrastructure is packaged into a
single transaction. This makes it all the more important to not mix multiple
responsibilities or aggregates when handling a command.

### Commands can be handled asynchronously. { data-toc-label="Asynchronous" }

Commands are processed asynchronously by default: `domain.process()` stores
the command, and the server handles it later. Set
`command_processing = "sync"` to handle commands in the caller's process.

With asynchronous processing, no caller waits for the result. When a handler fails, the
server logs the exception and calls the handler's `handle_error` method.
[Error Handling](../../guides/server/error-handling.md#subscription-error-flows)
describes the retries and the dead-letter queue of each subscription type.

## Best Practices

### Ensure idempotency. { data-toc-label="Idempotency" }

Command handling should be idempotent, meaning that handling the same command
multiple times should not produce unintended side effects. This can be achieved
by checking the current state before applying changes.

### Handle exceptions gracefully. { data-toc-label="Exception Handling" }

When an exception occurs, a command handler lets it propagate. The `@handle`
method runs inside a Unit of Work, which rolls back its pending changes on the
exception when the database supports transactions.
[What a rollback undoes](../foundations/changing-state.md#what-a-rollback-undoes)
lists the writes that a rollback keeps. With synchronous processing, the
exception reaches the caller of `domain.process()`.

### Validate commands. { data-toc-label="Validation" }

Make sure that commands are validated before processing. This can be done in a
separate validation layer or within the command handler itself.

### Return values only when necessary. { data-toc-label="Return Values" }

Only return values from command handlers when they are genuinely needed by the caller.
For example, return authentication tokens or newly created resource IDs, but not entire
entity representations. Return values should be small and relevant to the immediate needs
of the caller.

---

## Next steps

For practical details on defining and using command handlers in Protean, see the guide:

- [Command Handlers](../../guides/change-state/command-handlers.md): Defining handlers, return values, idempotency, and error handling.

For the read-side counterpart:

- [Query Handlers](./query-handlers.md): Processing structured read intents from projections (the read side of CQRS).

For design guidance:

- [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): When to use which, with decision tree and comparison table.
- [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping handlers thin by pushing logic into the domain model.
- [Command Idempotency](../../patterns/command-idempotency.md): Handling duplicate commands safely.
