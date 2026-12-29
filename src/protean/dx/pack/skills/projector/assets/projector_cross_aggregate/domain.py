"""Build one Balances projection from User and Transaction events.

Usage:
    user = User.register(email="alice@example.com", name="Alice")
    domain.repository_for(User).add(user)
    # TransactionProjector creates Alice's balance record at 0.

    txn = Transaction.transact(user_id=user.id, amount=100.0)
    domain.repository_for(Transaction).add(txn)
    # TransactionProjector adds 100 to Alice's balance.
"""

from decimal import Decimal

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import field

domain = Domain()
domain.config["event_processing"] = "sync"


class Registered(Event, part_of="User"):
    """Raised when a user registers."""

    user_id: str
    email: str = field(max_length=254)
    name: str = field(max_length=100)


class Transacted(Event, part_of="Transaction"):
    """Raised when a transaction changes a user's balance."""

    user_id: str
    amount: Decimal = field(precision=19, scale=4)


class User(Aggregate):
    """A registered user."""

    email: str = field(max_length=254)
    name: str = field(max_length=100)

    @classmethod
    def register(cls, email, name):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.id, email=email, name=name))
        return user


class Transaction(Aggregate):
    """An amount credited to or debited from a user."""

    user_id: str
    amount: Decimal = field(precision=19, scale=4)

    @classmethod
    def transact(cls, user_id, amount):
        txn = cls(user_id=user_id, amount=amount)
        txn.raise_(Transacted(user_id=user_id, amount=amount))
        return txn


class Balances(Projection):
    """A read model of each user's current balance."""

    user_id: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=100, default=None)
    balance: Decimal | None = field(precision=19, scale=4, default=None)


class TransactionProjector(
    Projector,
    projector_for=Balances,
    aggregates=[User, Transaction],
):
    """Writes Balances records from User and Transaction events."""

    @on(Registered)
    def on_registered(self, event: Registered):
        balance = Balances(user_id=event.user_id, name=event.name, balance=0)
        domain.repository_for(Balances).add(balance)

    @on(Transacted)
    def on_transacted(self, event: Transacted):
        balance = domain.repository_for(Balances).get(event.user_id)
        balance.balance += event.amount
        domain.repository_for(Balances).add(balance)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        user = User.register(email="alice@example.com", name="Alice")
        domain.repository_for(User).add(user)

        balance = domain.repository_for(Balances).get(user.id)
        print(f"User: {balance.name}, Balance: {balance.balance}")
        assert balance.balance == 0

        txn = Transaction.transact(user_id=user.id, amount=100.0)
        domain.repository_for(Transaction).add(txn)

        balance = domain.repository_for(Balances).get(user.id)
        print(f"After deposit: {balance.name}, Balance: {balance.balance}")
        assert balance.balance == Decimal("100.00")

        txn2 = Transaction.transact(user_id=user.id, amount=-30.0)
        domain.repository_for(Transaction).add(txn2)

        balance = domain.repository_for(Balances).get(user.id)
        print(f"After withdrawal: {balance.name}, Balance: {balance.balance}")
        assert balance.balance == Decimal("70.00")
        print("Cross-aggregate projector working correctly!")
