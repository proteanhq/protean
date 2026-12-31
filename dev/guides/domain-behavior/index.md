# Add Rules and Behavior

DDD CQRS ES

Once your domain elements exist, the next job is giving them rules: what counts as valid data, which business conditions must always hold, how state is allowed to change, and what the rest of the system hears about it afterwards.

For the conceptual foundation, see [Building Blocks](https://docs.proteanhq.com/dev/concepts/building-blocks/index.md).

## Guides in this section

### Validations

Validations check that data meets basic requirements before it is processed. You can constrain a field's type, mark it required, or make it unique. For common patterns there are built-in validators, and for domain-specific rules you can write your own.

[Learn more about validations →](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md)

### Invariants

An invariant is a business rule that must hold true at all times, and it is what keeps your domain objects consistent. Invariants come from business rules and policies rather than from the code, and Protean checks them automatically during initialization and on every state change.

[Learn more about invariants →](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md)

### Status Transitions

Most aggregates are state machines. An `Enum` field with `transitions` declares the allowed state-to-state moves right in the field declaration. Protean raises `ValidationError` on any move you did not allow. A state with no outgoing transitions is terminal, and `can_transition_to()` lets you check a move without raising `ValidationError`. It raises `IncorrectUsageError` for a name that is not a field of the class.

[Learn more about status transitions →](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md)

### Aggregate Mutation

Aggregates hold the state and behaviour of your domain, and mutating that state is how you implement a business operation. Write each operation as a named method that says what it does. Protean validates the result against the aggregate's invariants.

[Learn more about aggregate mutation →](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md)

### Raising Events

Domain events record state changes worth telling the rest of the system about. An aggregate raises a delta event when it mutates, and any entity in the cluster can raise one too. Protean dispatches these events for you, or you can publish them by hand.

[Learn more about raising events →](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md)

### Message Tracing & Enrichment

Protean tracks causal chains across commands and events, propagating correlation and causation IDs through each command-to-event chain. You can walk up to the root command, down to all its effects, or build the full causation tree in code. Enrichment hooks let you attach your own metadata, such as user context, tenant ID, or audit data, to every message. The event store persists this metadata in a `metadata.extensions` dict.

[Learn more about message tracing →](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)  |  [Learn more about message enrichment →](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md)

### Isolate Tenants by Row

A multi-tenant application stores a `tenant_id` on every row. Set the tenant once per request, filter queries by it, and read it in async handlers.

[Learn more about isolating tenants →](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/index.md)

### Domain Services

Some business logic does not belong to any single aggregate. A domain service holds that logic: stateless operations across several aggregates, workflows that span them, and rules that involve more than one object.

[Learn more about domain services →](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md)

### Error Handling

Raise, propagate, and handle domain exceptions, from aggregate invariants through command handlers to HTTP responses.

[Learn more about error handling →](https://docs.proteanhq.com/dev/guides/domain-behavior/error-handling/index.md)

See also

For design guidance and trade-offs, see the [Patterns](https://docs.proteanhq.com/dev/patterns/index.md) section, particularly [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md), [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md), and [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md).
