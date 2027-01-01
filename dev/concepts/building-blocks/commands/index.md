# Commands

In most applications, the code that *requests* a change (an API controller, a background job, a saga) is not the code that *performs* the change (the domain model). A command bridges that gap: it captures the caller's intent as an explicit, immutable data object that can be validated, serialized, routed, retried, and audited. All before any business logic runs.

Commands and [events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md) are complementary halves of a message-driven architecture. They differ in tense and semantics:

|               | Command                           | Event                                 |
| ------------- | --------------------------------- | ------------------------------------- |
| **Tense**     | Imperative, *do this*             | Past tense, *this happened*           |
| **Meaning**   | An intent that may be rejected    | A fact that has already occurred      |
| **Naming**    | `PlaceOrder`, `CancelReservation` | `OrderPlaced`, `ReservationCancelled` |
| **Consumers** | Exactly one command handler       | Zero or more event handlers           |
| **Outcome**   | May succeed or fail               | Always represents committed state     |

## Facts

### Commands express intentions.

Commands are not queries; they do not request data but rather express an intention to perform an action that changes the state of the system.

### Commands are essentially Data Transfer Objects (DTO).

They can only hold simple fields and Value Objects.

### Commands separate the request from the change.

A small system can call a method on an aggregate from an [application service](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md). A command separates the code that asks for a change from the code that makes it. The caller submits the command and does not know which handler runs it, or when. Protean can then store the command, send it to another process and run it again after a failure.

### Commands are immutable.

A command cannot change after its creation, so the intention it carries stays the same after it is sent. An assignment to a field raises `IncorrectUsageError`:

```
In [1]: command = PublishArticle(article_id="1")

In [2]: command.article_id = "2"
...
IncorrectUsageError: 'Event/Command Objects are immutable and cannot be modified once created'
```

A list, dict or set in a field refuses a change in place with the same exception. [Container fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes) states which nested values refuse changes.

### Commands trigger domain logic.

Commands are processed by [command handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md), which interact with the domain model to execute the intended action.

### Commands are named with verbs.

Commands should be named clearly and concisely, typically using verbs to indicate the action to be performed, such as `CreateOrder`, `UpdateCustomerInfo`, or `CancelReservation`. These terms should match with concepts in Ubiquitous Language.

## Structure

### Commands have **metadata**.

Headers and metadata such as timestamps, unique identifiers, and version numbers are included in commands for precise tracking of origin and intent.

### Commands are **versioned**.

Protean assigns each command a version number (defaulting to `1`), so commands can evolve over time. Set `__version__` on the class to override:

```
class Order(Aggregate):
    customer_id: str


class PlaceOrder(Command, part_of=Order):
    __version__ = 2

    customer_id: str
```

Since commands are handled by a single aggregate through a command handler, there is seldom a need to support multiple versions of commands at the same time.

### Commands are **timestamped**.

Each command carries a timestamp indicating when the command was initiated, which is crucial for processing incoming commands chronologically.

### Commands are written into streams.

Commands are written to and read from streams. Review the section on [Streams](https://docs.proteanhq.com/dev/concepts/foundations/streams/index.md) for a detailed explanation.

### Command objects are always valid.

Like other elements in Protean, a command is validated as soon as it is initialized. Protean checks that the command contains all required information and that its data is in the correct format.

## Persistence

### Commands do not persist data directly.

Commands themselves do not persist data but trigger domain operations that change the state of aggregates. Repositories then persist those aggregates.

### Commands can result in events.

Once a command has been successfully handled, it may result in domain events being published. These events can then be used to notify other parts of the system about the changes.

## Processing

### Commands are handled at once or later.

With synchronous processing, `domain.process()` runs the handler and returns its result. The caller waits. Choose it when the caller needs the result, or must know that the change was made before it continues.

With asynchronous processing, `domain.process()` stores the command and returns. The Protean server runs the handler later. Choose it when the work takes long, when the caller must not wait, or when several workers share the load.

Protean offers the same choice for [events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md), with the [`event_processing`](https://docs.proteanhq.com/dev/reference/configuration/#event_processing) setting.

### The server reads waiting commands from the event store or a broker.

The subscription type of the command handler decides where the server reads a command. With an `event_store` subscription, the server polls the event store:

With a `stream` subscription and the [outbox](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md) on, `domain.process()` also writes the command to the outbox. The outbox processor publishes the command to the broker, and the server reads it there:

A rollback of the Unit of Work that submitted a command has one of these results:

- **`stream` subscription**: The command reaches the outbox only on a commit, so the server never runs it.
- **`event_store` subscription**: The event store already holds the command, so the server still runs it. A SQL event store that shares the `default` database rolls the command back, and the server never runs it.

### An idempotency key marks a repeated submission.

A network retry or a double click can submit one request twice. The caller gives both submissions the same idempotency key. When the first one succeeded or waits for the server, Protean answers the second one with the stored result and does not run the handler again. This needs a [Redis connection](https://docs.proteanhq.com/dev/reference/configuration/#idempotency). Protean records the key after the handler of a synchronous command succeeds. When two synchronous submissions run at the same time, the handler can run for both. Protean stores the handler's result as JSON. When JSON cannot hold the result, Protean stores no record, and a repeat runs the handler again. Protean cannot create the key from the command's data, because only the caller knows whether a second submission is a retry or a new request. The key travels in the command's metadata, so the fields of the command hold only domain data.

### A deadline stops a command that waited too long.

A command can lose its purpose while it waits, such as a card charge for a checkout session that has expired. A command can carry a deadline, and Protean does not run its handler after that time. No aggregate loads and no event is raised. Retries recover from a failure, and a deadline limits how long the command stays useful. The [Expiring Stale Commands](https://docs.proteanhq.com/dev/patterns/expiring-stale-commands/index.md) pattern explains when to set one.

## Best Practices

### Keep commands simple.

Commands should be simple and focused on a single responsibility. This makes them easier to understand and maintain.

### Use a consistent naming convention.

Maintain a consistent naming convention for commands to ensure clarity and uniformity across the system.

### Ensure idempotency.

Command handling should be idempotent, meaning that handling the same command multiple times should result in the same state without unintended side effects.

### Secure sensitive data.

Be mindful of sensitive data within commands, especially when they are transmitted over a network. Make sure that appropriate security measures are in place to protect this data.

______________________________________________________________________

## Next steps

For practical details on defining and processing commands in Protean, see the guide:

- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Defining commands, submitting them, idempotency, and processing modes.

For design guidance:

- [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md): Ensuring commands can be safely retried without side effects.
