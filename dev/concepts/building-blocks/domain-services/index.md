# Domain Services

Domain services encapsulate domain logic that doesn't naturally fit within an [aggregate](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md), [entity](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) or [value object](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md). Specifically, they model business operations that require **two or more aggregates** as input, operations where the logic genuinely spans aggregate boundaries.

## The Problem

Consider placing an order that requires confirming the order and reserving inventory. Where should this logic go?

- **In the `Order` aggregate?** Then `Order` needs to know about `Inventory`, which violates aggregate boundaries and creates tight coupling.
- **In the command handler?** Then business rules (like "sufficient stock must be available") leak into the application layer, bypassing the domain model.
- **In a domain service?** The service receives both aggregates, validates cross-aggregate invariants, and confirms the order. The business logic stays in the domain layer where it belongs. An event handler then reacts to the order's event and sends the inventory a command to reserve stock, in a separate transaction.

Domain services solve the specific problem of **cross-aggregate business logic that doesn't belong to any single aggregate**.

## Facts

### Domain Services encapsulate cross-aggregate logic.

Domain services contain business logic that spans two or more aggregates. They provide a place for operations that can't be naturally assigned to a single aggregate.

### Domain Services enforce cross-aggregate business rules.

Domain services can enforce business rules that apply to operations spanning multiple aggregates, using `@invariant.pre` and `@invariant.post` decorators. They ensure that the rules are consistently applied across the domain model.

### Domain Services change one aggregate.

A domain service reads several aggregates to check its invariants, and changes only one of them, the primary aggregate. The handler that calls the service saves that aggregate. The primary aggregate raises an event, and an event handler issues a command that changes the other aggregate later. This keeps to [one aggregate per transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md).

### Domain Services should follow Ubiquitous Language.

The names of domain services should clearly indicate their purpose. A meaningful name helps to communicate the service's role within the domain model.

### Domain Services coordinate operations.

Domain services often coordinate complex operations that involve multiple aggregates. They orchestrate the interactions between these aggregates to achieve a specific business outcome.

### Domain Services are stateless between calls.

Domain services do not persist their own state or maintain data between invocations. While they may hold references to aggregates during execution (as instance attributes), they do not retain state after the operation completes.

### Domain Services define clear interfaces.

Domain services define clear and explicit interfaces, named to reflect the business functionality. These interfaces describe the operations that the service provides, making the service's role and capabilities clear.

### Domain Services are invoked by application-layer elements.

Elements in the application layer invoke domain services to perform domain operations: [command handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md), [application services](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md), or [event handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md). The handler is responsible for loading aggregates from repositories, passing them to the domain service, and persisting the result.

## An operation from handler to saved order

This `OrderPlacementService` checks the inventory stock and confirms an order:

`OrderConfirmed` carries the ordered items. An event handler in the order's cluster reacts to it and issues a command to each inventory. The inventory's command handler reserves the stock in its own transaction.

## Choosing a form

You can write a domain service in three forms:

| Criterion                   | Class methods | Instance methods | Callable class      |
| --------------------------- | ------------- | ---------------- | ------------------- |
| Can have invariants         | No            | Yes              | Yes                 |
| Can have several operations | Yes           | Yes              | No (one `__call__`) |

Two questions decide between instance methods and a callable class:

1. **How many operations does the service have?** For one operation, a callable class is the simpler shape.
1. **Does a `pre` invariant apply to only some of the operations?** Then write a callable class for each operation, because Protean runs every invariant of a service around each of its public methods. When every invariant applies to every operation, write one class with instance methods.

[Define the service](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/#define-the-service) shows the code of each form.

## Domain Service, Application Service and Command Handler

The three elements coordinate behavior at different levels:

| Aspect                      | Domain Service                                            | Application Service                                    | Command Handler                                                                                                                                                |
| --------------------------- | --------------------------------------------------------- | ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Contains business logic** | Yes, rules across aggregates                              | No, orchestration only                                 | No, orchestration only                                                                                                                                         |
| **Works on**                | Two or more aggregates, and changes one                   | The aggregates that the operation reads, and saves one | The aggregates that the operation reads, and saves one                                                                                                         |
| **Has invariants**          | Yes (`@invariant.pre` and `@invariant.post`)              | No                                                     | No                                                                                                                                                             |
| **Called by**               | Command handlers, application services and event handlers | External callers, such as an API or a CLI              | Protean, for a command passed to `domain.process()`                                                                                                            |
| **Returns a value**         | Optional                                                  | Yes                                                    | Only when the command is [handled synchronously](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/#command-handlers-can-return-values) |

The [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md) pattern helps you choose between the last two.

## When NOT to Use Domain Services

Domain services are a specialized tool for cross-aggregate logic. Do not use them when:

- **The logic involves only one aggregate**: If the business rule can be expressed as an invariant or method on a single aggregate, it belongs there. Domain services require `part_of` to list at least two aggregates.
- **You need orchestration without business rules**: If you only load an aggregate, call a method, and save it, use command handlers and application services for that work.
- **You want a reusable utility function**: Domain services model business operations from the ubiquitous language, not technical utilities.

______________________________________________________________________

## Next steps

For practical details on defining and using domain services in Protean, see the guide:

- [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md): Defining a domain service in each of its three forms, adding invariants, and calling it from a handler.

For design guidance:

- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Balancing logic between domain services, aggregates, and handlers.
- [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md): Choosing the right orchestration layer.
