# Application Services

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Application services connect the external API layer to the domain model. They
orchestrate business logic and use cases without exposing the underlying domain
complexity. They encapsulate and coordinate operations, making them reusable
and easier to manage, ensuring that all interactions with
the domain are consistent and controlled.

For background on how application services orchestrate use cases, see
[Application Services concept](../../concepts/building-blocks/application-services.md).

## Defining an Application Service

An Application Service is a class that subclasses `ApplicationService`:

```python hl_lines="36 38 45"
--8<-- "guides/change-state/008/domain.py:full"
```

1. The `ApplicationService` base class with `part_of=User` declares an
Application Service associated with the `User` aggregate. The `part_of`
option is mandatory. Every Application Service must be linked to exactly one
aggregate.

2. The `@use_case` decorator on `register_user` marks the method as a use case
entry point. It automatically wraps the method body in a `UnitOfWork` context,
providing transaction management.

3. The `@use_case` decorator on `activate_user` follows the same pattern. Each
use case method represents a distinct business operation, receives plain Python
arguments, and can return values directly to the caller.

Unlike command handlers (which are dispatched via `domain.process()`),
application services are instantiated and called directly. A use case runs
inside a Unit of Work, so call it after the domain is initialized (the example
above ends with `auth.init()`). Call it inside a domain context
too, such as `with auth.domain_context():`. Without one, the call raises
`ConfigurationError`:

```python
--8<-- "guides/change-state/008/domain.py:call"
```

Because you call application services directly, they are ideal for synchronous
request-response workflows where the caller needs an immediate result.

## The `@use_case` Decorator

The `@use_case` decorator is imported from `protean` and is the primary
mechanism for marking methods as use case entry points:

```python
--8<-- "guides/change-state/application-services/001/domain.py:import"
```

It does the following:

1. **Unit of Work wrapping**: Every method decorated with `@use_case` is
automatically enclosed in a `UnitOfWork` context. If the method completes
successfully, the UoW commits all pending changes. If an exception is raised,
the UoW rolls back all changes.

2. **Execution logging**: The decorator logs the invocation of each use case
at the INFO level, providing traceability for debugging and auditing.

3. **Domain context check**: The decorator raises `ConfigurationError` when no
domain context is active, because the Unit of Work needs a domain to open
against.

```python
# fragment
--8<-- "guides/change-state/application-services/001/domain.py:service"
```

!!!note
    Only methods decorated with `@use_case` are automatically wrapped in a
    Unit of Work. Regular methods on an Application Service class do not
    receive this treatment. You can add helper methods without the decorator,
    but they will not have automatic transaction management.

??? info "Internal workflow"

    ```mermaid
    sequenceDiagram
        autonumber
        participant App as API Layer
        participant AS as Application Service
        participant R as Repository
        participant Agg as Aggregate

        App->>AS: Call use case method
        AS->>AS: Begin UnitOfWork
        AS->>R: Load aggregate
        R-->>AS: Aggregate
        AS->>Agg: Invoke domain method
        Agg->>Agg: Mutate state
        Agg-->>AS: Updated aggregate
        AS->>R: Persist aggregate
        AS->>AS: Commit UnitOfWork
        AS-->>App: Return value
    ```

    1. **API Layer Calls Use Case Method**: The external layer (e.g., a REST
    controller, GraphQL resolver, or CLI handler) instantiates the Application
    Service and calls the appropriate use case method with plain Python arguments.

    1. **UnitOfWork Begins**: The `@use_case` decorator automatically opens a
    `UnitOfWork` context before the method body executes.

    1. **Application Service Loads Aggregate**: If the use case operates on an
    existing aggregate, the service retrieves it from the repository using
    `current_domain.repository_for(Aggregate).get(id)`.

    1. **Aggregate Receives Method Call**: The application service invokes the
    relevant domain method on the aggregate, passing the necessary parameters.

    1. **Aggregate Mutates**: The aggregate applies business rules, validates
    invariants, and changes its internal state. It may also raise domain events.

    1. **Application Service Persists Aggregate**: The service persists the
    mutated aggregate back to the repository using `repository.add()`.

    1. **UnitOfWork Commits**: Upon successful completion of the method, the
    `UnitOfWork` commits all pending changes to the persistence store and
    publishes any raised domain events.

    1. **Return Value Delivered**: The return value from the use case method is
    passed directly back to the calling API layer, enabling immediate feedback
    (e.g., a newly created entity ID).

## Return Values

Application Services execute synchronously and always return values directly
to the caller. This is one of their key advantages for request-response
workflows.

Common return value patterns:

```python
# fragment
--8<-- "guides/change-state/application-services/002/domain.py:service"
```

This direct return capability distinguishes Application Services from both
Command Handlers (whose return values depend on sync/async processing mode)
and Event Handlers (which never return values). Application Services always
execute synchronously, so the caller always receives the return value
immediately.

## Unit of Work

Use case methods always execute within a `UnitOfWork` context, if the method completes
successfully, all changes are committed; if an exception is raised, everything
is rolled back.

For details on how the Unit of Work pattern works, see the
[Unit of Work](unit-of-work.md) guide.

!!!note
    Change one aggregate per transaction. The Unit of Work does not enforce
    this design rule: it commits every aggregate it holds. When aggregates of
    more than one class raise events in one Unit of Work, it logs this warning:
    "Multiple aggregate types modified in a single UnitOfWork". See
    [One transaction, one aggregate](unit-of-work.md#one-transaction-one-aggregate). An Application Service method can load
    multiple aggregates to perform the business process, but should never
    persist more than one at a time. Event handlers should sync the other
    aggregates eventually, in response to domain events.

## Error Handling

Application Services handle errors differently from Command and Event
Handlers. Because they execute synchronously with the caller always present,
there is no `handle_error` hook method. Instead, exceptions propagate
directly to the caller.

When an exception occurs inside a `@use_case` method, the `UnitOfWork`
context manager rolls back all uncommitted changes before re-raising the
exception. This ensures that no partial state is persisted, maintaining
data consistency.

```python
# fragment
--8<-- "guides/change-state/application-services/003/domain.py:errors"
```

**Best Practices:**

- Keep use case methods focused on orchestration so that domain-level errors
are raised by the aggregate, not the service.
- Let domain validation errors propagate to the API layer, where you can map
them to the appropriate HTTP status.
- Use the API layer for cross-cutting concerns like logging failed operations,
not the application service itself.

## Testing Application Services

Application services are tested by calling use case methods directly and
asserting on the return values and persisted state:

```python
# fragment
--8<-- "guides/change-state/application-services/002/domain.py:tests"
```

Because application services always execute synchronously, no special
configuration is needed. You call the method and assert on the result.

---

!!! seealso "See also"
    **Concept overview:** [Application Services](../../concepts/building-blocks/application-services.md): Orchestrating use cases between external callers and the domain model.

    **Related guides:**

    - [Command Handlers](./command-handlers.md): The async alternative for fire-and-forget command processing.
    - [Repositories](./repositories.md): Persisting and retrieving aggregates.
    - [Unit of Work](./unit-of-work.md): Transaction management and commit lifecycle.

    **Patterns:**

    - [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): When to use which, with decision tree and comparison table.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping application services thin by delegating to domain logic.
