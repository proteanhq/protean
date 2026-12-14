"""Domain elements that the tests in this package share.

The database-backed and cache-backed projections cover both truncation paths.
"""

from protean import Aggregate, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Float, Identifier, String


class User(Aggregate):
    email: String()
    name: String()

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.id, email=email, name=name))
        return user


class Registered(Event, part_of=User):
    user_id: Identifier()
    email: String()
    name: String()


class ProfileUpdated(Event, part_of=User):
    """A user changed their profile name. No projector handles this event, so a rebuild skips it."""

    user_id: Identifier()
    new_name: String()


class Transaction(Aggregate):
    user_id: Identifier()
    amount: Float()

    @classmethod
    def transact(cls, user_id: str, amount: float):
        transaction = cls(user_id=user_id, amount=amount)
        transaction.raise_(Transacted(user_id=user_id, amount=amount))
        return transaction


class Transacted(Event, part_of=Transaction):
    user_id: Identifier()
    amount: Float()


class Balances(Projection):
    user_id: Identifier(identifier=True)
    name: String()
    balance: Float(default=0.0)


class TransactionProjector(
    Projector, projector_for=Balances, aggregates=[Transaction, User]
):
    @on(Registered)
    def on_registered(self, event: Registered):
        balance = Balances(user_id=event.user_id, name=event.name, balance=0)
        current_domain.repository_for(Balances).add(balance)

    @on(Transacted)
    def on_transacted(self, event: Transacted):
        balance = current_domain.repository_for(Balances).get(event.user_id)
        if balance:
            balance.balance += event.amount
        else:
            balance = Balances(user_id=event.user_id, name="", balance=event.amount)
        current_domain.repository_for(Balances).add(balance)


class UserDirectory(Projection):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class UserDirectoryProjector(Projector, projector_for=UserDirectory, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered):
        entry = UserDirectory(user_id=event.user_id, email=event.email, name=event.name)
        current_domain.repository_for(UserDirectory).add(entry)


class CachedSummary(Projection, cache="default"):
    """A user summary held in a cache. A rebuild removes its entries from the cache."""

    user_id: Identifier(identifier=True)
    name: String()


class CachedSummaryProjector(Projector):
    @on(Registered)
    def on_registered(self, event: Registered):
        entry = CachedSummary(user_id=event.user_id, name=event.name)
        current_domain.cache_for(CachedSummary).add(entry)


class FailingProjector(Projector):
    """A projector that raises an exception on every event it handles."""

    @on(Registered)
    def on_registered(self, event: Registered):
        raise RuntimeError("Deliberate failure in projector handler")
