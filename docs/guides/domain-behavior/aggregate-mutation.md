# Mutating Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to change an aggregate's state in a method, change several fields
together, and change an event-sourced aggregate. To learn why state changes go
through methods, see
[Aggregates](../../concepts/building-blocks/aggregates.md#aggregates-change-state-through-their-own-methods).

## Change state in a method

1. Add a method to the aggregate, and name it after the business operation.
2. Update the attributes in the method.
3. [Raise an event](raising-events.md) that records the change.

Here `withdraw()` lowers the balance and raises `AccountWithdrawn`. The invariant
refuses a balance below the overdraft limit:

```python hl_lines="18-23 25-28"
--8<-- "guides/domain-behavior/002/domain.py:full"
```

Call the method from a [command handler](../change-state/command-handlers.md), an
[application service](../change-state/application-services.md) or an
[event handler](../consume-state/event-handlers.md). The handler loads the
aggregate from its repository, calls the method and saves the aggregate.

A change that satisfies every invariant shows on the aggregate at once:

```shell hl_lines="8"
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: account.to_dict()
Out[3]:
{'account_number': '1234',
 'balance': 500.0,
 'overdraft_limit': 50.0,
 'id': '73e6826c-cae0-4fbf-b42b-7edefc030968',
 '_version': -1}
```

A change that breaks an invariant raises `ValidationError`, and the balance stays
as it was. The error carries the invariant's message under the key that the
invariant raises it with, here `_entity`:

```shell hl_lines="3 7"
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(1100.0)
---------------------------------------------------------------------------
ValidationError                           Traceback (most recent call last)
...
ValidationError: {'_entity': ['Balance cannot be below overdraft limit']}
```

[How it works](../../concepts/philosophy/always-valid.md#how-it-works) lists the
checks that each assignment runs. An
[identifier](../../reference/fields/arguments.md#identifier) cannot change once it
is set.

## Change several fields together

When the state between two assignments would break an invariant, make both
assignments in one [`atomic_change`](invariants.md#atomic-changes) block.

## Change an event-sourced aggregate

Raise an event in the business method, and change the fields in the event's
`@apply` method. `raise_()` calls the `@apply` method:

```python
--8<-- "guides/domain-behavior/aggregate-mutation/001/domain.py:es_order"
```

A field change outside an `@apply` method raises `IncorrectUsageError`, on
the aggregate and on each of its entities.
[Change state with `@apply`](raising-events.md#es-raise-apply) gives the rules for
the first event and for a failed check.

---

!!! seealso "See also"
    **Concept overview:** [Aggregates](../../concepts/building-blocks/aggregates.md): Aggregate consistency, invariants, and state changes.

    **Related guides:**

    - [Invariants](invariants.md): Business rules that enforce aggregate consistency.
    - [Raising Events](raising-events.md): Recording and propagating state changes as domain events.
    - [Validations](validations.md): Field-level constraints enforced during mutation.

    **Patterns:**

    - [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md): Protecting aggregate internals with controlled mutation methods.
    - [Aggregate State Machines](../../patterns/aggregate-state-machines.md): Modeling aggregate lifecycle transitions.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping business logic in the aggregate, not the handler.
