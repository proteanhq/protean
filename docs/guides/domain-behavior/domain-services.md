# Domain services

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define a domain service, give it invariants and call it from a
handler. To learn when an operation needs a domain service, see
[Domain Services](../../concepts/building-blocks/domain-services.md).

## Define the service

Subclass `DomainService`, and list the aggregates it works on in `part_of`. The
list is required and holds two or more aggregates. Put the logic for a single
aggregate on the aggregate itself.

Change only one aggregate, the primary one, and read the others.
[Domain Services change one aggregate](../../concepts/building-blocks/domain-services.md#domain-services-change-one-aggregate)
explains how the other aggregates follow.

Write the service in one of three forms.
[Choosing a form](../../concepts/building-blocks/domain-services.md#choosing-a-form)
compares them.

### Write class methods for a service with no invariants

Each class method takes everything the operation needs. This one checks the stock
itself and returns the order:

```python hl_lines="2"
# fragment
--8<-- "guides/domain-behavior/008/domain.py:service"
```

Call the method on the class, and pass an aggregate as the first argument:

```python
# fragment
OrderPlacementService.place_order(order, inventories)
```

Protean does not run the service's invariants around a class method. Use one of
the next two forms for a service with invariants.

### Write instance methods for several operations

Pass the aggregates to the constructor, and write one method for each operation:

```python hl_lines="2 9"
# fragment
--8<-- "guides/domain-behavior/007/domain.py:service"
```

Create the service, and call the method on the instance:

```python
# fragment
service = OrderPlacementService(order, inventories)
service.place_order()
```

### Write a callable class for one operation

Put the operation in `__call__`:

```python hl_lines="2 9"
# fragment
--8<-- "guides/domain-behavior/006/domain.py:service"
```

```python
# fragment
service = place_order(order, inventories)
service()
```

## Add invariants

Mark a method with `@invariant.pre` to check the aggregates before the operation
runs. Mark it with `@invariant.post` to check them after the operation. When a
`pre` invariant fails, the call raises `ValidationError` and the operation never
runs.

Write a rule here only when it needs more than one aggregate. A rule on a single
aggregate belongs in [that aggregate](invariants.md).

Protean checks the invariants around each public method and `__call__`. Follow these
rules for the methods of the service:

- Start the name of a helper method with `_`, so that a call to it runs no checks.
- Put no decorator built with `functools.wraps` on a public method. Protean runs no
  checks around such a method. Decorate a `_` helper, and call it from the public
  method.
- Write the operation as a plain `def` with no `yield`. On an `async def` or
  generator method, the `post` invariants run before the body.

The [`DomainService` reference][protean.DomainService] lists the methods that Protean
wraps.

## Call the service from a handler

Load the aggregates from their repositories, call the service, and save only the
primary aggregate:

```python
# fragment
--8<-- "guides/domain-behavior/domain-services/001/domain.py:handler"
```

An event handler reacts to `OrderConfirmed` and issues a command to each
inventory, which reserves the stock in its own transaction.
[Chapter 13 of the tutorial](../../tutorials/bookshelf/13-domain-services.md)
builds that part of the flow.

Check the stock again in the inventory's command handler before it reserves. The
service reads the inventory as it was loaded, so two orders placed at the same
time can both pass its check.

## Put the parts together

This service has two `pre` and two `post` invariants. It confirms the order, and
the `OrderConfirmed` event lists each ordered product and quantity:

```python hl_lines="101-145"
--8<-- "guides/domain-behavior/006/domain.py:full"
```

The last invariant checks that the event lists every ordered item, because an item
missing from the event would never be reserved.

---

!!! seealso "See also"
    **Concept overview:** [Domain Services](../../concepts/building-blocks/domain-services.md): When and why to use domain services for cross-aggregate business logic.

    **Related guides:**

    - [Invariants](invariants.md): Business rules enforced on aggregates, entities, and domain services.
    - [Aggregate Mutation](aggregate-mutation.md): How state changes work inside aggregates.
    - [Command Handlers](../change-state/command-handlers.md): Orchestrating state changes from commands.
    - [Application Services](../change-state/application-services.md): Coordinating use cases.

    **Patterns:**

    - [One Aggregate per Transaction](../../patterns/one-aggregate-per-transaction.md): Why domain services persist only one aggregate.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping business logic in the domain, not handlers.
    - [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): Choosing the right orchestration layer.
