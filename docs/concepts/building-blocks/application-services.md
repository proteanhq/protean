# Application Services

Application services coordinate use-cases. They take requests from the external
world (API controllers, CLI commands, background jobs) and pass the work to the
domain model. An application service receives a request, orchestrates the
necessary [aggregates](./aggregates.md) and
[domain services](./domain-services.md), and
returns a result.

Application services are one of two ways for external callers to trigger
domain operations. The other is a [command](./commands.md) processed by a
[command handler](./command-handlers.md). A domain can use both.

## Facts

### Application services are always associated with an aggregate. { data-toc-label="Linked to Aggregate" }

Every application service declares the aggregate it operates on. This
association scopes the service to a single aggregate cluster, keeping the
boundary of responsibility clear.

### Application services orchestrate, not decide. { data-toc-label="Thin Orchestration" }

An application service does not contain business logic. It loads an aggregate,
calls a method on it, and persists the result. The aggregate and domain
services hold the business rules. If an application service starts making
business decisions, move that logic into the domain model.

### Each use-case method runs within a Unit of Work. { data-toc-label="Transactions" }

Use-case methods are automatically wrapped in a Unit of Work. All aggregate
mutations, [event](./events.md) publications, and persistence operations within
a single use-case are committed as one atomic transaction, or rolled back
entirely if something fails.

### Application services return values synchronously. { data-toc-label="Return Values" }

An application service runs in the caller's process, and the caller gets the
return value of the method. This suits a request that needs an answer, such as the
ID of a new resource or an authentication token. A
[command handler](./command-handlers.md) returns its value to the caller only under
synchronous processing. The return value of an
[event handler](./event-handlers.md) reaches no caller.

### Errors reach the caller. { data-toc-label="Errors" }

The caller waits for the use case, so an exception from the method goes to the
caller after the Unit of Work rolls back. An application service has no
`handle_error` hook.

### Application services invoke domain logic. { data-toc-label="Invoke Domain Logic" }

The typical flow inside an application service method is:
load the aggregate through a [repository](./repositories.md), call one or more
methods on the aggregate (or pass it to a domain service), and then persist
the result. The application service coordinates; the domain model acts.

### Application services are named after use-cases. { data-toc-label="Use-Case Naming" }

Service and method names should reflect what the business operation achieves
(`place_order`, `register_customer`, `cancel_subscription`) not the technical
mechanism. This keeps the application layer aligned with the ubiquitous
language.

### Application services and command handlers can run side by side. { data-toc-label="Beside Command Handlers" }

A [command handler](./command-handlers.md) receives a
[command](./commands.md) DTO and performs the same orchestration an
application service would. It can also be invoked asynchronously. A domain can
send some requests through commands and call application services for others,
and both work with state-stored and event-sourced aggregates.

## Best Practices

### Keep application services thin. { data-toc-label="Keep Thin" }

If an application service method grows beyond loading, calling, and
persisting, it is likely absorbing domain logic. Extract that logic into the
aggregate or a domain service.

### One use-case per method. { data-toc-label="One Use-Case" }

Each method should represent a single, cohesive business operation. Combining
multiple use-cases into one method makes error handling ambiguous and
transaction boundaries unclear.

### Let the domain model enforce rules. { data-toc-label="Domain Rules" }

Validation and invariant enforcement belong in the aggregate, not the
application service. The application service trusts the domain model to reject
invalid state.

---

## Next steps

For practical details on defining and using application services in Protean, see the guide:

- [Application Services](../../guides/change-state/application-services.md): Defining a service, marking and calling use cases, returning values, and handling errors.

For design guidance:

- [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping orchestration layers thin by pushing logic into the domain model.
