# Command Handlers

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to write the class that receives a [command](./commands.md), changes an
aggregate and saves it. To learn what a command handler is responsible for, see
[Command Handlers](../../concepts/building-blocks/command-handlers.md).

## Define a command handler {#defining-a-command-handler}

Subclass `CommandHandler`, and name the aggregate in `part_of`. Write one method for
each command, and decorate it with `@handle`. In the method, load the aggregate, call
its method, and save it with `add()`:

```python hl_lines="20-22 44-49"
--8<-- "guides/change-state/007/domain.py:full"
```

Give each command one handler method in the whole domain. A second method for the same
command in the same class raises `NotSupportedError`. A method for it in another handler
class raises `IncorrectUsageError`.

Protean finds the method from the command's type, so you register no route.

The [`CommandHandler` reference][protean.CommandHandler] lists every class keyword.

## Return a value to the caller {#return-values-from-command-handlers}

Return the value from the handler method:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:import"
--8<-- "guides/change-state/command-handlers/001/domain.py:handler"
```

Process the command with `asynchronous=False` to get the value back:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:process_sync"
```

A command that the server handles later has no value for the caller.
`domain.process()` then returns the command's position in the event store:

```python
--8<-- "guides/change-state/command-handlers/001/domain.py:process_async"
```

The [`Domain.process` reference][protean.domain.Domain.process] states each case in which it
returns `None`. To set the mode for the whole domain, see
[Handle a command at once or later](./commands.md#synchronous-vs-asynchronous-processing).

## Read the idempotency key {#idempotency-in-handlers}

A caller can [send an idempotency key](./commands.md#idempotency) with a command. Read
the key from the command's metadata, and pass it to an external service that accepts
one:

```python
--8<-- "guides/change-state/command-handlers/002/domain.py:stripe"
--8<-- "guides/change-state/command-handlers/002/domain.py:handler"
```

A handler that adds to a value, such as a counter, can store the keys it processed on
the aggregate and skip a repeated one. The
[Command Idempotency](../../patterns/command-idempotency.md) pattern shows this and
other checks.

## Handle an error {#error-handling}

With `asynchronous=False`, catch the exception around `domain.process()`. The
exception of the handler reaches that call.

For a command that the server handles, define a `handle_error` class method. The server
calls it with the exception and the message:

```python
--8<-- "guides/change-state/command-handlers/003/domain.py:handler"
```

Use `handle_error` to log the failure or to notify someone.
[Custom error handling](../server/error-handling.md#custom-error-handling) states what
happens to the message afterwards.

## Retry transient failures {#retrying-transient-failures}

Set `retries` to run a handler again after an error such as a dropped connection or a
timeout:

```python
--8<-- "guides/change-state/command-handlers/004/domain.py:handler"
```

Set `retry_exceptions` to name the exceptions that Protean retries. Your list replaces
the configured one:

```python
--8<-- "guides/change-state/command-handlers/005/domain.py:handler"
```

[Transient retry](../server/error-handling.md#transient-retry) states what each attempt
rolls back, how a nested handler behaves, and how to turn the retry on for the whole
domain.

## Test a command handler {#testing-command-handlers}

Process a command with `asynchronous=False`, and check the state of the aggregate:

```python
# fragment
--8<-- "guides/change-state/007/domain.py:tests"
```

To handle every command at once in your tests, set `command_processing = "sync"` in the
configuration of the test domain. To test a return value, assert on the result of
`domain.process()`.

---

!!! seealso "See also"
    **Concept overview:** [Command Handlers](../../concepts/building-blocks/command-handlers.md): The role of command handlers in processing commands and persisting state.

    **Related guides:**

    - [Commands](./commands.md): Defining commands and submitting them for processing.
    - [Repositories](./repositories.md): Persisting and retrieving aggregates.
    - [Application Services](./application-services.md): An alternative to command handlers for synchronous use cases.
    - [Unit of Work](./unit-of-work.md): Transaction management and commit lifecycle.

    **Reference:**

    - [Sequential Processing](../../reference/server/sequential-by.md): Handle the commands with one value in order.

    **Patterns:**

    - [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): When to use which, with decision tree and comparison table.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping handlers thin by pushing logic into the domain model.
    - [Command Idempotency](../../patterns/command-idempotency.md): Handling duplicate commands safely.
