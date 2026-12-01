"""Build one Balances projection from User and Transaction events.

Usage:
    user = User.register(email="alice@example.com", name="Alice")
    domain.repository_for(User).add(user)
    # TransactionProjector creates Alice's balance record at 0.

    txn = Transaction.transact(user_id=user.id, amount=100.0)
    domain.repository_for(Transaction).add(txn)
    # TransactionProjector adds 100 to Alice's balance.
"""

from decimal import Decimal as D

from protean import Domain
from protean.core.projector import on
from protean.fields import Decimal, Identifier, String

domain = Domain()
domain.config["event_processing"] = "sync"


@domain.event(part_of="User")
class Registered:
    """Raised when a user registers."""

    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


@domain.event(part_of="Transaction")
class Transacted:
    """Raised when a transaction changes a user's balance."""

    user_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class User:
    """A registered user."""

    email: String(required=True)
    name: String(required=True)

    @classmethod
    def register(cls, email, name):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.id, email=email, name=name))
        return user


@domain.aggregate
class Transaction:
    """An amount credited to or debited from a user."""

    user_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    @classmethod
    def transact(cls, user_id, amount):
        txn = cls(user_id=user_id, amount=amount)
        txn.raise_(Transacted(user_id=user_id, amount=amount))
        return txn


@domain.projection
class Balances:
    """A read model of each user's current balance."""

    user_id: Identifier(identifier=True)
    name: String()
    balance: Decimal(precision=19, scale=4)


@domain.projector(
    projector_for=Balances,
    aggregates=[User, Transaction],
)
class TransactionProjector:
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


if __name__ == "__main__":
    domain.init(traverse=False)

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
        assert balance.balance == D("100.00")

        txn2 = Transaction.transact(user_id=user.id, amount=-30.0)
        domain.repository_for(Transaction).add(txn2)

        balance = domain.repository_for(Balances).get(user.id)
        print(f"After withdrawal: {balance.name}, Balance: {balance.balance}")
        assert balance.balance == D("70.00")
        print("Cross-aggregate projector working correctly!")
