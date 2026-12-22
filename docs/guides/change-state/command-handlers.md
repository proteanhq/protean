# Command Handlers

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Commands carry intent, but someone needs to act on them. Command handlers carry
out the work a command asks for. They receive a command, load the right
aggregate, call the appropriate domain method, and persist the result. They
keep your aggregates free of infrastructure concerns and your API layer free of
domain logic.

For background on how command handlers fit the CQRS architecture, see
[Command Handlers concept](../../concepts/building-blocks/command-handlers.md).

## Defining a Command Handler

A Command Handler is a class that subclasses `CommandHandler`:

```python hl_lines="20-22 44-49"
--8<-- "guides/change-state/007/domain.py:full"
```

### Class keywords

The [`CommandHandler`](../../reference/domain-elements/element-bases.md#command-handler)
reference lists each class keyword it accepts.
[Deadlines and Timeouts](commands.md#deadlines-and-timeouts) covers `timeout`,
[Retrying transient failures](#retrying-transient-failures) covers `retries`,
`backoff` and `retry_exceptions`, and
[Sequential processing](../../reference/server/sequential-by.md) covers
`sequential_by`.

### The `@handle` decorator

Each method that processes a command is decorated with `@handle`, imported from
`protean`:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:import"
```

`@handle(CommandClass)` registers the method as the handler for that command
type. It also wraps the method body in a [Unit of Work](./unit-of-work.md),
providing automatic transaction management. A single command can only be
handled by one handler method across the entire domain. Protean enforces
one-handler-per-command.

### How routing works

When you call `domain.process(command)`, Protean uses the command's `part_of`
aggregate to find the registered command handler for that aggregate. It then
looks up the `@handle`-decorated method that matches the command's type and
invokes it. You never need to wire this routing manually. It is all derived
from the `part_of` associations on the command and command handler.

### Stream Category {#stream-category}

Command handlers automatically subscribe to commands in their associated aggregate's [stream category](../../concepts/async-processing/stream-categories.md). When a command is processed, it is routed to the appropriate handler based on the command's target aggregate and its stream category.

For example, if an `Order` aggregate has a stream category of `order`, its command handler will listen for commands on the `order:command` stream category. Commands are stored in streams following the pattern `<domain>::<stream_category>-<aggregate_id>`.

Unlike event handlers, command handlers **cannot** override their stream category. The stream category is always derived from the `part_of` aggregate. As a result, Protean always routes commands to the single handler responsible for the target aggregate.

Learn more about stream categories and message routing in the [Stream Categories](../../concepts/async-processing/stream-categories.md) guide.

??? info "Internal workflow"

    ```mermaid
    sequenceDiagram
      autonumber
      App->>Domain: domain.process(command)
      Domain->>Event Store: Store command
      Domain->>Command Handler: Dispatch command
      Command Handler->>Command Handler: Extract data and Load aggregate
      Command Handler->>Aggregate: Invoke method
      Aggregate->>Aggregate: Mutate
      Aggregate-->>Command Handler: Done
      Command Handler->>Command Handler: Persist aggregate
    ```

    1. **Application Submits Command**: The application calls `domain.process(command)`,
    which enriches the command with metadata and writes it to the event store.

    1. **Command is Stored**: Protean persists the command to the event store
    before any processing occurs, so an audit trail exists even if the
    handler fails.

    1. **Domain Dispatches to Handler**: The domain identifies the correct command
    handler based on the command's `part_of` aggregate and dispatches it.

    1. **Command Handler Loads Aggregate**: The command handler loads the target
    aggregate from the repository using `current_domain.repository_for()`.

    1. **Aggregate Mutates**: The handler invokes the appropriate method on the
    aggregate, which applies business rules, validates invariants, and changes
    its internal state.

    1. **Command Handler Persists Aggregate**: The handler persists the modified
    aggregate back to the repository, committing changes within the Unit of Work.

## Return Values from Command Handlers

Command handlers can optionally return values to the caller when processed synchronously. This behavior is determined by how the command is processed by the domain.

### Synchronous Processing

When commands are processed synchronously, the command handler's return value is passed back to the caller. This is useful for:

- Returning newly created resource identifiers
- Providing validation or processing results
- Returning calculated values or status information

To process a command synchronously and receive its return value:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:process_sync"
```

Example of a command handler that returns a value:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:handler"
```

### Asynchronous Processing

When commands are processed asynchronously (the default behavior), the command handler's return value is not passed back to the caller. Instead, the domain's `process` method returns the position of the command in the event store. Inside a unit of work, a `sql` event store that shares the `default` database holds the command until the commit, and `process` returns `None`:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:process_async"
```

In asynchronous processing, commands are handled in the background by the Protean Engine, and any return values from the command handler are ignored.

### Configuring Default Processing Behavior

The default command processing behavior can be configured in the domain's configuration:

```toml
# ...
command_processing = "sync"  # or "async"
# ...
```

When set to `"sync"`, every command is handled at once, except one submitted
with `asynchronous=True` while a Unit of Work is active. That command runs after
the Unit of Work commits, in its own Unit of Work. When set to `"async"`,
commands are queued for the server unless submitted with `asynchronous=False`.

## Idempotency in Handlers

When a command is submitted with an idempotency key (via
`domain.process(command, idempotency_key="...")`), the key is available in the
handler through the command's metadata:

```python
--8<-- "guides/change-state/command-handlers/002/domain.py:handler"
```

This is useful for:

- **Pass-through to external APIs**: Many services (Stripe, payment processors)
  accept idempotency keys natively. Passing the same key ensures end-to-end
  retry safety.
- **Handler-level deduplication**: For additive operations (incrementing
  counters, adding items), the handler can check the key against a set of
  previously processed keys stored on the aggregate.

For detailed patterns including natural idempotency, check-then-act, and
event-sourced aggregate strategies, see the
[Command Idempotency](../../patterns/command-idempotency.md) pattern guide.

## Unit of Work

Each command handler method runs within a `UnitOfWork` context. If the method
completes successfully, Protean commits all changes. If the method raises an
exception, Protean rolls everything back.

For details on how the Unit of Work pattern works, see the
[Unit of Work](unit-of-work.md) guide.

!!!note
    Change one aggregate per transaction. The Unit of Work does not enforce
    this design rule: it commits every aggregate it holds. When aggregates of
    more than one class raise events in one Unit of Work, it logs this warning:
    "Multiple aggregate types modified in a single UnitOfWork". See
    [One transaction, one aggregate](unit-of-work.md#one-transaction-one-aggregate). A Command Handler method can load multiple
    aggregates to perform the business process, but should never persist more
    than one at a time. Other aggregates should be synced eventually through
    domain events.

## Error Handling

Error handling differs between synchronous and asynchronous command processing:

- **Synchronous** (`asynchronous=False`): Exceptions raised in the handler
  propagate directly to the caller (the code that called `domain.process()`).
  The UoW is rolled back automatically. There is no `handle_error` hook. The
  caller is responsible for catching and handling the exception.

- **Asynchronous** (default): The Protean Engine catches exceptions during
  background processing and invokes the handler's `handle_error` class method
  (if defined). The engine then reports the message as failed, and the
  subscription's retry settings decide whether the message runs again.
  `handle_error` runs on each failed attempt. Since
  there is no caller waiting for a response, the `handle_error` hook is the
  only mechanism for custom error recovery. See
  [Subscription error flows](../server/error-handling.md#subscription-error-flows)
  for each subscription type's retries and its dead-letter queue.

### The `handle_error` Method

You can define a `handle_error` class method in your command handler to handle exceptions:

```python
--8<-- "guides/change-state/command-handlers/003/domain.py:handler"
```

### How It Works

1. When an exception occurs in a command handler method, the Protean Engine catches it.
2. The engine logs detailed error information including stack traces.
3. The engine calls the command handler's `handle_error` method, passing:
   - The original exception that was raised
   - The command message being processed when the exception occurred
4. After `handle_error` returns, the engine reports the message as failed. The
   subscription's retry settings decide whether the message runs again, and
   `handle_error` runs on each failed attempt.

### Handling Errors in the Error Handler

If an exception occurs within the `handle_error` method itself, the Protean Engine catches that exception too, logs it, and keeps running.

```python
# fragment
@classmethod
def handle_error(cls, exc: Exception, message):
    try:
        # Potentially risky error handling logic
        ...
    except Exception as error_exc:
        # The handler catches this secondary exception and logs it itself
        logger.error(f"Error in error handler: {error_exc}")
```

### Best Practices

1. Keep error handlers simple, and avoid logic that might itself fail.
2. Use error handlers for logging, notification, and simple recovery.
3. Don't throw exceptions from error handlers unless absolutely necessary.
4. Consider enabling [transient-failure retries](#retrying-transient-failures)
   for recoverable infrastructure errors.

## Retrying transient failures

Handlers can automatically retry when they fail with a *transient*
infrastructure error, such as a dropped connection or a timeout. Enable it
per handler with `retries`:

```python
--8<-- "guides/change-state/command-handlers/004/domain.py:handler"
```

Each attempt opens its own Unit of Work, so a failed attempt is rolled back
cleanly before the next one. Some handlers run inside an outer Unit of Work,
such as another handler or a use case that calls `domain.process()`
synchronously. Such a handler does not retry and ignores its own `retries` and
`retry_exceptions`. Its exception propagates to the outermost handler, which
re-runs the whole chain in a fresh Unit of Work when its own policy covers the
exception. Otherwise the exception reaches the caller. Protean retries only the
exceptions that count as transient, which by default are `ConnectionError`,
`TimeoutError`, and `SendError`. Narrow or widen the set with
`retry_exceptions`:

```python
--8<-- "guides/change-state/command-handlers/005/domain.py:handler"
```

Transient retry is separate from the version-conflict (OCC) retry for
`ExpectedVersionError`. The two combine, each with its own attempt budget.
Transient retry is opt-in and disabled unless `retries` is set or
`server.transient_retry` is enabled. The same options work on event
handlers. See
[`server.transient_retry`](../../reference/configuration/index.md) for the
domain-wide defaults.

## Testing Command Handlers

The simplest way to test a command handler is to submit a command
synchronously and verify the resulting state:

```python
# fragment
--8<-- "guides/change-state/007/domain.py:tests"
```

Key points:

- Use `asynchronous=False` to process the command synchronously in tests, so
  the handler runs immediately and you can assert on the result.
- Configure `command_processing = "sync"` in your test domain config to make
  this the default for all tests.
- You can also test return values directly:
  `result = test_domain.process(cmd, asynchronous=False)`.

---

!!! seealso "See also"
    **Concept overview:** [Command Handlers](../../concepts/building-blocks/command-handlers.md): The role of command handlers in processing commands and persisting state.

    **Related guides:**

    - [Commands](./commands.md): Defining commands and submitting them for processing.
    - [Repositories](./repositories.md): Persisting and retrieving aggregates.
    - [Application Services](./application-services.md): An alternative to command handlers for synchronous use cases.
    - [Unit of Work](./unit-of-work.md): Transaction management and commit lifecycle.

    **Patterns:**

    - [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): When to use which, with decision tree and comparison table.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping handlers thin by pushing logic into the domain model.
    - [Command Idempotency](../../patterns/command-idempotency.md): Handling duplicate commands safely.
