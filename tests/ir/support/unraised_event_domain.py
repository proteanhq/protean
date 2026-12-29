"""Domain module for the UNRAISED_EVENT tests.

The rule reads each aggregate and entity method body through the behavioral
view. An event counts as raised when one method both calls ``raise_`` and
constructs that event. The rule parses this source and runs none of it, so the
raises need no running domain.

``self.raise_(Opened(...))`` records two separate facts: a ``raise_`` call and a
construction of ``Opened``. The rule matches the two facts within one method. It keys on the ``raise_`` method name and the constructed event, and
never on the receiver role.
"""

from protean import Aggregate, Entity, Event
from protean.fields import field


class Opened(Event, part_of="Account"):
    account_id: str | None = None


class Closed(Event, part_of="Account"):
    account_id: str | None = None


class Account(Aggregate):
    """Aggregate whose ``Closed`` event nothing raises.

    ``open`` raises ``Opened`` through ``self.raise_``.
    """

    name: str | None = field(max_length=50, default=None)

    def open(self):
        self.raise_(Opened(account_id=self.id))


class Registered(Event, part_of="User"):
    user_id: str | None = None


class User(Aggregate):
    """Aggregate that raises ``Registered`` through the factory idiom in ``register``.

    The raise is on a local ``user``, so the receiver role is ``UNKNOWN``.
    """

    name: str | None = field(max_length=50, default=None)

    @classmethod
    def register(cls, name):
        user = cls(name=name)
        user.raise_(Registered(user_id=user.id))
        return user


class Dispatched(Event, part_of="Order"):
    order_id: str | None = None


class Shipped(Event, part_of="Order", published=True):
    order_id: str | None = None


class Order(Aggregate):
    """Aggregate whose ``Shipped`` event is registered ``published`` and never raised.

    ``dispatch`` raises ``Dispatched``. A published event that nothing raises is
    still in scope for this rule.
    """

    name: str | None = field(max_length=50, default=None)

    def dispatch(self):
        self.raise_(Dispatched(order_id=self.id))


class Noted(Event, part_of="Note"):
    note_id: str | None = None


class Note(Aggregate):
    """Aggregate with no methods, so the rule flags its ``Noted`` event as unraised.

    The index reaches this source. The case contrasts with a fail-open cluster,
    whose classes the index cannot reach.
    """

    text: str | None = field(max_length=50, default=None)


class LineAdded(Event, part_of="Basket"):
    basket_id: str | None = None


class BasketLine(Entity, part_of="Basket"):
    """Entity that raises ``LineAdded``.

    The rule scans entity methods as well as aggregate methods.
    """

    sku: str | None = field(max_length=50, default=None)

    def add(self):
        self.raise_(LineAdded(basket_id=self.id))


class Basket(Aggregate):
    name: str | None = field(max_length=50, default=None)
    lines: list[BasketLine] = field(default_factory=list)


class AbstractBase(Aggregate):
    """Aggregate registered ``abstract``, so the rule skips its ``BaseCreated`` event.

    Every other rule that walks clusters also excludes an abstract aggregate's
    cluster.
    """

    name: str | None = field(max_length=50, default=None)


class BaseCreated(Event, part_of="AbstractBase"):
    base_id: str | None = None


class Ledger(Aggregate, fact_events=True):
    """Aggregate registered with ``fact_events``.

    The rule excludes its generated fact event, which nothing raises.
    """

    balance: str | None = field(max_length=50, default=None)


class Prepared(Event, part_of="Workflow"):
    workflow_id: str | None = None


class Drafted(Event, part_of="Workflow"):
    workflow_id: str | None = None


class Workflow(Aggregate):
    """Aggregate whose ``draft`` method constructs ``Drafted`` and never raises it.

    ``prepare`` raises ``Prepared`` through ``self.raise_``. A construction
    alone is no raise, so the rule flags ``Drafted`` and leaves ``Prepared``.
    The case also proves that the rule matches within one method. A check per
    class would find the ``raise_`` in ``prepare`` and the construction in
    ``draft``. It would then clear ``Drafted`` by mistake.
    """

    name: str | None = field(max_length=50, default=None)

    def prepare(self):
        self.raise_(Prepared(workflow_id=self.id))

    def draft(self):
        event = Drafted(workflow_id=self.id)
        return event


class Vanished(Event, part_of="GhostAggregate"):
    ghost_id: str | None = None


class Journal(Aggregate):
    """Aggregate whose methods import their events from ``journal_events``.

    ``void``, ``reverse`` and ``archive`` raise their events through an
    absolute, a relative and an aliased import, and those events count as
    raised. ``flag`` imports ``Flagged`` and never raises it, so ``Flagged``
    stays unraised. ``tally`` uses the name ``Tallied`` as a comprehension's
    loop variable before it raises the imported event.
    """

    name: str | None = field(max_length=50, default=None)

    def void(self):
        from tests.ir.support.journal_events import Voided

        self.raise_(Voided(journal_id=self.id))

    def reverse(self):
        from .journal_events import Reversed

        self.raise_(Reversed(journal_id=self.id))

    def archive(self):
        from tests.ir.support.journal_events import Archived as JournalArchived

        self.raise_(JournalArchived(journal_id=self.id))

    def flag(self):
        from tests.ir.support.journal_events import Flagged

        return Flagged(journal_id=self.id)

    def tally(self, rows):
        from tests.ir.support.journal_events import Tallied

        names = [Tallied(journal_id=self.id) for Tallied in rows]
        self.raise_(Tallied(journal_id=self.id))
        return names
