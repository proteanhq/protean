# Mutating Aggregates

DDD CQRS ES

Here is how to change an aggregate's state in a method, change several fields together, and change an event-sourced aggregate. To learn why state changes go through methods, see [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#aggregates-change-state-through-their-own-methods).

## Change state in a method

1. Add a method to the aggregate, and name it after the business operation.
1. Update the attributes in the method.
1. [Raise an event](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md) that records the change.

Here `withdraw()` lowers the balance and raises `AccountWithdrawn`. The invariant refuses a balance below the overdraft limit:

```
from protean import Aggregate, Domain, Event, invariant
from protean.exceptions import ValidationError
from protean.fields import field

banking = Domain()


class AccountWithdrawn(Event, part_of="Account"):
    account_number: str
    amount: float


class Account(Aggregate):
    account_number: str = field(max_length=50, unique=True)
    balance: float | None = None
    overdraft_limit: float = 0.0

    @invariant.post
    def balance_must_be_greater_than_or_equal_to_overdraft_limit(self):
        if self.balance < -self.overdraft_limit:
            raise ValidationError(
                {"_entity": ["Balance cannot be below overdraft limit"]}
            )

    def withdraw(self, amount: float):
        self.balance -= amount  # Update account state (mutation)

        self.raise_(AccountWithdrawn(account_number=self.account_number, amount=amount))
```

Call the method from a [command handler](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md), an [application service](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) or an [event handler](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md). The handler loads the aggregate from its repository, calls the method and saves the aggregate.

A change that satisfies every invariant shows on the aggregate at once:

```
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

A change that breaks an invariant raises `ValidationError`, and the balance stays as it was. The error carries the invariant's message under the key that the invariant raises it with, here `_entity`:

```
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(1100.0)
---------------------------------------------------------------------------
ValidationError                           Traceback (most recent call last)
...
ValidationError: {'_entity': ['Balance cannot be below overdraft limit']}
```

[How it works](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#how-it-works) lists the checks that each assignment runs. An [identifier](https://docs.proteanhq.com/dev/reference/fields/arguments/#identifier) cannot change once it is set.

## Change several fields together

When the state between two assignments would break an invariant, make both assignments in one [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) block.

## Change an event-sourced aggregate

Raise an event in the business method, and change the fields in the event's `@apply` method. `raise_()` calls the `@apply` method:

```
class OrderPlaced(Event, part_of="Order"):
    order_id: str


class OrderConfirmed(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls):
        order = cls._create_new()
        order.raise_(OrderPlaced(order_id=order.id))
        return order

    def confirm(self):
        # Don't set self.status here. Raise an event instead.
        self.raise_(OrderConfirmed(order_id=self.id))

    @apply
    def when_placed(self, event: OrderPlaced):
        # The first event sets the identifier, so a replay restores it
        self.id = event.order_id

    @apply
    def when_confirmed(self, event: OrderConfirmed):
        # State mutation happens here, triggered by raise_()
        self.status = "CONFIRMED"
```

A field change outside an `@apply` method raises `IncorrectUsageError`, on the aggregate and on each of its entities. [Change state with `@apply`](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#es-raise-apply) gives the rules for the first event and for a failed check.

______________________________________________________________________

See also

**Concept overview:** [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Aggregate consistency, invariants, and state changes.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that enforce aggregate consistency.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Recording and propagating state changes as domain events.
- [Validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md): Field-level constraints enforced during mutation.

**Patterns:**

- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Protecting aggregate internals with controlled mutation methods.
- [Aggregate State Machines](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md): Modeling aggregate lifecycle transitions.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping business logic in the aggregate, not the handler.
