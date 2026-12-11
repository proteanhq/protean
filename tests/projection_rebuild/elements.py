"""Domain elements that the tests in this package share.

The database-backed and cache-backed projections cover both truncation paths.
"""

from protean import current_domain
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.fields import Float, Identifier, String


class User(BaseAggregate):
    email: String()
    name: String()

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.id, email=email, name=name))
        return user


class Registered(BaseEvent):
    user_id: Identifier()
    email: String()
    name: String()


class ProfileUpdated(BaseEvent):
    """A user changed their profile name. No projector handles this event, so a rebuild skips it."""

    user_id: Identifier()
    new_name: String()


class Transaction(BaseAggregate):
    user_id: Identifier()
    amount: Float()

    @classmethod
    def transact(cls, user_id: str, amount: float):
        transaction = cls(user_id=user_id, amount=amount)
        transaction.raise_(Transacted(user_id=user_id, amount=amount))
        return transaction


class Transacted(BaseEvent):
    user_id: Identifier()
    amount: Float()


class Balances(BaseProjection):
    user_id: Identifier(identifier=True)
    name: String()
    balance: Float(default=0.0)


class TransactionProjector(BaseProjector):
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


class UserDirectory(BaseProjection):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class UserDirectoryProjector(BaseProjector):
    @on(Registered)
    def on_registered(self, event: Registered):
        entry = UserDirectory(user_id=event.user_id, email=event.email, name=event.name)
        current_domain.repository_for(UserDirectory).add(entry)


class CachedSummary(BaseProjection):
    """A user summary held in a cache. A rebuild removes its entries from the cache."""

    user_id: Identifier(identifier=True)
    name: String()


class CachedSummaryProjector(BaseProjector):
    @on(Registered)
    def on_registered(self, event: Registered):
        entry = CachedSummary(user_id=event.user_id, name=event.name)
        current_domain.cache_for(CachedSummary).add(entry)


class FailingProjector(BaseProjector):
    """A projector that raises an exception on every event it handles."""

    @on(Registered)
    def on_registered(self, event: Registered):
        raise RuntimeError("Deliberate failure in projector handler")
