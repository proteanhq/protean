# Exceptions

The public exceptions of Protean are in `protean.exceptions`. Each one except `ProteanDeprecationWarning` subclasses `ProteanException`, so `except ProteanException` catches them all.

[Handle Domain Errors](https://docs.proteanhq.com/dev/guides/domain-behavior/error-handling/index.md) shows where to catch them, and which HTTP status each one gets in a FastAPI application. [Init & Runtime Diagnostics](https://docs.proteanhq.com/dev/reference/init-diagnostics/index.md) lists the diagnostic codes an exception can carry.

## Base classes

### `ProteanException`

**What raises it:** Protean raises only its subclasses. An application can subclass it for its own errors.

**What to do:** Catch it where every Protean error gets the same treatment. When the raise carries a diagnostic code, `code` names it, and `rationale` and `fix` explain it. `codes` lists every code when several failures were merged.

### `ProteanExceptionWithMessage`

**What raises it:** Protean raises only its subclasses, `ValidationError` and `InvalidDataError`.

**What to do:** Read `messages`, which holds the error messages, often keyed by field name.

## Validation and state

### `ValidationError`

**What raises it:** A field refuses a value, or an invariant fails. A `unique` field raises it on save when another record holds the value. Publishing an empty message to a broker raises it too.

**What to do:** Show `messages` to whoever sent the input. A retry with the same input fails again.

### `InvalidDataError`

**What raises it:** Application code, for data of the wrong type. When a message is neither a command nor an event, Protean raises a [`DeserializationError`](#deserializationerror) with an `InvalidDataError` as its `__cause__`.

**What to do:** Look at the producer of the data. A retry fails again.

### `InvalidStateError`

**What raises it:** Application code, when the current state of an aggregate does not permit the operation. Protean does not raise it.

**What to do:** Load the aggregate again and check its state before another attempt.

### `InvalidOperationError`

**What raises it:** Application code, when a business rule refuses the operation. Protean raises it in these cases:

- Code changes an identifier that is already set.
- An aggregate raises an event before the database has assigned its identifier.
- Code commits or rolls back a Unit of Work that is not in progress.

**What to do:** Correct the calling code. The message names the operation.

### `InsufficientDataError`

**What raises it:** A subscriber with `idempotent=True` receives a payload whose `metadata.headers.id` is missing, blank or too long.

**What to do:** Make the producer send a message id, or remove `idempotent` from the subscriber.

## Lookups

### `ObjectNotFoundError`

**What raises it:** `get()` or `find_by()` on a repository, or `get()` on a view or an association, finds no match.

**What to do:** Treat it as "not found". Check the identifier.

### `TooManyObjectsError`

**What raises it:** `find_by()` on a repository, or `get()` on an association, matches more than one object.

**What to do:** Narrow the criteria, or use a query that returns several objects.

## Commands and transactions

### `DuplicateCommandError`

**What raises it:** `domain.process()` with `raise_on_duplicate=True`, when the idempotency key was already submitted.

**What to do:** Do not submit the command again. The first submission may still wait for a worker, so the exception does not prove that the command ran. `original_result` holds what the first call returned, when there is a value.

### `CommandExpiredError`

**What raises it:** `domain.process()`, when it runs a command synchronously after the command's deadline. It raises before it stores the command, and the handler does not run.

The server raises nothing for a command that expires while it waits. It skips the command, does not retry it, and emits a `handler.skipped` trace. With `command_processing` set to `"sync"`, an asynchronous command submitted inside a Unit of Work runs after the commit. When such a command has expired by then, the commit raises `TransactionError`. Protean adds one to the `protean.command.expired` metric when `domain.process()` or a commit refuses an expired command, and when the server skips one. The `command_type` label holds the command's type. A command that expires in a Unit of Work that rolls back adds nothing, and neither does one that `protean eventstore replay` refuses.

**What to do:** Send a new command if the request still matters. `command_type` and `deadline` identify the expired one. See [Set a deadline](https://docs.proteanhq.com/dev/guides/change-state/commands/#deadlines-and-timeouts).

### `ExpectedVersionError`

**What raises it:** A save or an event append, when another writer changed the aggregate or the stream since it was loaded.

**What to do:** Load the aggregate again and repeat the operation. Handlers can do this automatically, as [Version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) describes.

### `TransactionError`

**What raises it:** `UnitOfWork.commit()`, in these cases:

- The database commit fails for a reason other than a version conflict.
- A nested Unit of Work called `rollback()` without an exception.
- The outermost Unit of Work commits under the context of a domain other than the one it started in.
- Code commits a Unit of Work again after a failed commit in which the SQL event store wrote its messages.
- After the commit, publishing to a broker, a synchronous event handler or a deferred command fails.

`UnitOfWork.rollback()` raises it when the outermost Unit of Work rolls back under the context of a domain other than the one it started in.

Work of a second domain raises it in these cases:

- A Unit of Work starts under one domain's context inside an open Unit of Work of another domain.
- A repository of one domain reads or writes inside an open Unit of Work of another domain. Event-sourced and projection repositories raise too.
- `add()` runs with no Unit of Work open, on a repository of a domain other than the active one. `add()` starts its Unit of Work in the active domain.
- An aggregate that is not event-sourced reads its stored child entities while its own domain is active and the open Unit of Work belongs to another domain. The aggregate reads them when it is built or loaded, also when a DAO from `outside_uow()` loads it. A `list[OrderItem]` field reads nothing when the constructor receives its children. An `OrderItem | None` field reads nothing when the constructor receives its child or `None`.
- `rebuild_projection()` of one domain runs inside an open Unit of Work of another domain. So does `rebuild_all_projections()` of a domain that has a projection.
- A synchronous event handler of one domain sends a synchronous command under another domain's context.

The Unit of Work of a command handler or an event handler starts in the active domain. Protean stores a synchronous command in its domain's event store before the Unit of Work of its handler starts. When that Unit of Work raises `TransactionError`, the stored command stays there, and no handler runs it later.

For a failed commit, `extra_info` on the exception holds `original_exception`, `original_message`, `sessions`, `events_count` and `messages_count`.

[Version retry](https://docs.proteanhq.com/dev/reference/configuration/#version-retry) reruns a handler for `ExpectedVersionError`. It does not rerun one for `TransactionError`.

**What to do:** For a failed commit, read `__cause__` for the original error. Check what is stored before you retry, because a retry can apply the changes twice. When publishing, a synchronous event handler or a deferred command failed, the changes are already stored. When a Unit of Work writes to several databases, one can commit before another fails. For work of a second domain, run [each domain's work in its own domain context](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/#a-unit-of-work-holds-the-work-of-one-domain), one Unit of Work after the other.

## Infrastructure

### `DatabaseError`

**What raises it:** The Elasticsearch adapter, when a request fails, and the memory adapter, when a raw query is malformed. The SQL adapters raise the errors of SQLAlchemy.

**What to do:** Read `__cause__` for the original error. The Elasticsearch adapter also sets it as `original_exception`.

### `SendError`

**What raises it:** Application code, when a call to an external service fails. Protean does not raise it.

**What to do:** Raise it from a handler to have the handler retried when transient retry is enabled.

### `DeserializationError`

**What raises it:** Reading a stored or received message, when a required field is missing, the data does not fit the command or event, the checksum does not match, or the message is neither a command nor an event.

**What to do:** Read `message_id`, `error` and `context`, then correct the message or add an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md).

## Setup and usage

### `ConfigurationError`

**What raises it:** Creating or initializing a domain whose configuration or elements are invalid, such as an unknown provider or an unset environment variable.

**What to do:** Correct the configuration that the message names, and start again.

### `IncorrectUsageError`

**What raises it:** A declaration or a call that breaks a rule of the framework, such as an entity with no `part_of`. Most raise when the class is created or when the domain initializes.

**What to do:** Correct the code that the message names.

### `NotSupportedError`

**What raises it:** An operation that the object or the adapter does not have, such as a filter on a cache-backed projection, or creating an instance of an abstract class.

**What to do:** Use an adapter that declares the capability, or another operation.

### `NoDomainException`

**What raises it:** A `protean` command, when the module that `--domain` names does not exist or holds no domain.

**What to do:** Correct the `--domain` path.

## Warnings

### `ProteanDeprecationWarning`

**What raises it:** A call to a deprecated Protean API. It is a warning category, and code continues unless a filter turns it into an error.

**What to do:** Change to the replacement that the message names. See [Enforce it in CI](https://docs.proteanhq.com/dev/reference/versioning-policy/#enforce-it-in-ci).
