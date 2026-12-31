# Commands

In most applications, the code that *requests* a change (an API controller, a
background job, a saga) is not the code that *performs* the change (the domain
model). A command bridges that gap: it captures the caller's intent as an
explicit, immutable data object that can be validated, serialized, routed,
retried, and audited. All before any business logic runs.

Commands and [events](./events.md) are complementary halves of a message-driven
architecture. They differ in tense and semantics:

| | Command | Event |
|---|---------|-------|
| **Tense** | Imperative, *do this* | Past tense, *this happened* |
| **Meaning** | An intent that may be rejected | A fact that has already occurred |
| **Naming** | `PlaceOrder`, `CancelReservation` | `OrderPlaced`, `ReservationCancelled` |
| **Consumers** | Exactly one command handler | Zero or more event handlers |
| **Outcome** | May succeed or fail | Always represents committed state |

## Facts

### Commands express intentions. { data-toc-label="Intentions" }
Commands are not queries; they do not request data but rather express an
intention to perform an action that changes the state of the system.

### Commands are essentially Data Transfer Objects (DTO). { data-toc-label="Data Transfer Objects" }
They can only hold simple fields and Value Objects.

### Commands separate the request from the change. { data-toc-label="Separation" }
A small system can call a method on an aggregate from an
[application service](./application-services.md). A command separates the code that
asks for a change from the code that makes it. The caller submits the command and does
not know which handler runs it, or when. Protean can then store the command, send it to
another process and run it again after a failure.

### Commands are immutable. { data-toc-label="Immutability" }
A command cannot change after its creation, so the intention it carries stays the same
after it is sent. An assignment to a field raises `IncorrectUsageError`:

```shell
In [1]: command = PublishArticle(article_id="1")

In [2]: command.article_id = "2"
...
IncorrectUsageError: 'Event/Command Objects are immutable and cannot be modified once created'
```

A list, dict or set in a field refuses a change in place with the same exception.
[Container fields](../../reference/fields/container-fields.md#in-place-changes) states
which nested values refuse changes.

### Commands trigger domain logic. { data-toc-label="Domain Logic" }
Commands are processed by [command handlers](./command-handlers.md), which
interact with the domain model to execute the intended action.

### Commands are named with verbs. { data-toc-label="Naming" }
Commands should be named clearly and concisely, typically using verbs to
indicate the action to be performed, such as `CreateOrder`,
`UpdateCustomerInfo`, or `CancelReservation`. These terms should match with
concepts in Ubiquitous Language.

## Structure

### Commands have **metadata**. { data-toc-label="Metadata" }
Headers and metadata such as timestamps, unique identifiers, and version
numbers are included in commands for precise tracking of origin and intent.

### Commands are **versioned**. { data-toc-label="Versioning" }
Protean assigns each command a version number (defaulting to `1`), so commands
can evolve over time. Set `__version__` on the class to override:

```python hl_lines="6"
--8<-- "concepts/building-blocks/commands/001/domain.py:versioned"
```

Since commands are handled by a single aggregate through a command handler,
there is seldom a need to support multiple versions of commands at the same
time.

### Commands are **timestamped**. { data-toc-label="Timestamp" }
Each command carries a timestamp indicating when the command was initiated,
which is crucial for processing incoming commands chronologically.

### Commands are written into streams.  { data-toc-label="Command Streams" }
Commands are written to and read from streams. Review the section on
[Streams](../foundations/streams.md) for a detailed explanation.

### Command objects are always valid. { data-toc-label="Validation" }
Like other elements in Protean, a command is validated as soon as it is
initialized. Protean checks that the command contains all required information
and that its data is in the correct format.

## Persistence

### Commands do not persist data directly. { data-toc-label="Persistence" }
Commands themselves do not persist data but trigger domain operations that
change the state of aggregates. Repositories then persist those aggregates.

### Commands can result in events. { data-toc-label="Events" }
Once a command has been successfully handled, it may result in domain events
being published. These events can then be used to notify other parts of the
system about the changes.

## Processing

### Commands are handled at once or later. { #commands-are-handled-at-once-or-later data-toc-label="Sync and Async" }
With synchronous processing, `domain.process()` runs the handler and returns its
result. The caller waits. Choose it when the caller needs the result, or must know that
the change was made before it continues.

```mermaid
sequenceDiagram
  autonumber
  API Controller->>Domain: command object (asynchronous=False)
  Domain->>Event Store: Store command
  Domain->>Command Handler: Process command immediately
  Command Handler-->>Domain: Return result (if any)
  Domain-->>API Controller: Return result
```

With asynchronous processing, `domain.process()` stores the command and returns. The
Protean server runs the handler later. Choose it when the work takes long, when the
caller must not wait, or when several workers share the load.

Protean offers the same choice for [events](./events.md), with the
[`event_processing`](../../reference/configuration/index.md#event_processing)
setting.

### The server reads waiting commands from the event store or a broker. { #the-server-reads-waiting-commands-from-the-event-store-or-a-broker data-toc-label="Command Delivery" }
The subscription type of the command handler decides where the server reads a command.
With an `event_store` subscription, the server polls the event store:

```mermaid
sequenceDiagram
  autonumber
  API Controller->>Domain: command object (asynchronous=True)
  Domain->>Event Store: Store command with asynchronous=True
  Domain-->>API Controller: Return the command's position

  Note over Protean Server: Later, asynchronously...

  Protean Server->>Event Store: Poll for unprocessed commands
  Event Store-->>Protean Server: Return command
  Protean Server->>Command Handler: Process command
  Protean Server->>Event Store: Update processed position
```

With a `stream` subscription and the [outbox](../async-processing/outbox.md) on,
`domain.process()` also writes the command to the outbox. The outbox processor publishes
the command to the broker, and the server reads it there:

```mermaid
sequenceDiagram
  autonumber
  API Controller->>Domain: command object (asynchronous=True)
  Domain->>Event Store: Store command with asynchronous=True
  Domain->>Outbox: Write command
  Domain-->>API Controller: Return the command's position

  Note over Protean Server: Later, asynchronously...

  Protean Server->>Outbox: Poll for unpublished messages
  Protean Server->>Broker: Publish command
  Broker-->>Protean Server: Deliver command
  Protean Server->>Command Handler: Process command
  Protean Server->>Broker: Acknowledge command
```

A rollback of the Unit of Work that submitted a command has one of these results:

- **`stream` subscription**: The command reaches the outbox only on a commit, so the
  server never runs it.
- **`event_store` subscription**: The event store already holds the command, so the server
  still runs it. A SQL event store that shares the `default` database rolls the command
  back, and the server never runs it.

### An idempotency key marks a repeated submission. { data-toc-label="Idempotency Keys" }
A network retry or a double click can submit one request twice. The caller gives both
submissions the same idempotency key. When the first one succeeded or waits for the
server, Protean answers the second one with the stored result and does not run the
handler again. This needs a
[Redis connection](../../reference/configuration/index.md#idempotency).
Protean records the key after the handler of a synchronous command succeeds. When two
synchronous submissions run at the same time, the handler can run for both.
Protean stores the handler's result as JSON. When JSON cannot hold the result, Protean
stores no record, and a repeat runs the handler again.
Protean cannot create the key from the command's data, because only the caller knows
whether a second submission is a retry or a new request. The key travels in the
command's metadata, so the fields of the command hold only domain data.

### A deadline stops a command that waited too long. { data-toc-label="Deadlines" }
A command can lose its purpose while it waits, such as a card charge for a checkout
session that has expired. A command can carry a deadline, and Protean does not run its
handler after that time. No aggregate loads and no event is raised. Retries recover
from a failure, and a deadline limits how long the command stays useful. The
[Expiring Stale Commands](../../patterns/expiring-stale-commands.md) pattern explains
when to set one.

## Best Practices

### Keep commands simple. { data-toc-label="Simplicity" }
Commands should be simple and focused on a single responsibility. This makes
them easier to understand and maintain.

### Use a consistent naming convention. { data-toc-label="Consistency" }
Maintain a consistent naming convention for commands to ensure clarity and
uniformity across the system.

### Ensure idempotency. { data-toc-label="Idempotency" }
Command handling should be idempotent, meaning that handling the same command
multiple times should result in the same state without unintended side effects.

### Secure sensitive data. { data-toc-label="Security" }
Be mindful of sensitive data within commands, especially when they are
transmitted over a network. Make sure that appropriate security measures are in
place to protect this data.

---

## Next steps

For practical details on defining and processing commands in Protean, see the guide:

- [Commands](../../guides/change-state/commands.md): Defining commands, submitting them, idempotency, and processing modes.

For design guidance:

- [Command Idempotency](../../patterns/command-idempotency.md): Ensuring commands can be safely retried without side effects.
