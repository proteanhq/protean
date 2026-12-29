from datetime import datetime

from protean import Aggregate, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto, field


class User(Aggregate):
    email: str | None = None
    name: str | None = None

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.id, email=email, name=name))
        return user


class Registered(Event, part_of=User):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None


class LoggedIn(Event, part_of=User):
    user_id: str | None = None


class LoggedOut(Event, part_of=User):
    user_id: str | None = None


class Token(Projection):
    key: str = auto(identifier=True)
    user_id: str
    email: str


class FullUser(Projection):
    email: str = field(identifier=True, max_length=255)
    name: str | None = None


class NewUserReport(Projection):
    email: str = field(identifier=True, max_length=255)
    name: str | None = None
    registered_at: datetime = field(default_factory=datetime.now)


class TokenProjector(Projector, projector_for=Token, aggregates=[User]):
    @on(LoggedIn)
    def on_logged_in(self, event: LoggedIn):
        token = Token(user_id=event.user_id, email=event.email, key=event.key)
        current_domain.repository_for(Token).add(token)

    @on(LoggedIn)
    def on_logged_in_2(self, event: LoggedIn): ...

    @on(LoggedOut)
    def on_logged_out(self, event: LoggedOut):
        token = current_domain.repository_for(Token).get(event.user_id)
        current_domain.repository_for(Token)._dao.delete(token)


class FullUserProjector(Projector, projector_for=FullUser, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered):
        pass

    @on(LoggedIn)
    def on_logged_in(self, event: LoggedIn):
        pass

    @on(LoggedOut)
    def on_logged_out(self, event: LoggedOut):
        pass


class NewUserProjector(Projector, projector_for=NewUserReport, aggregates=[User]):
    @on(Registered)
    def on_registered(self, event: Registered):
        pass


class Transaction(Aggregate):
    user_id: str | None = None
    amount: float | None = None
    at: datetime = field(default_factory=datetime.now)

    @classmethod
    def transact(cls, user_id: str, amount: float):
        transaction = cls(user_id=user_id, amount=amount)
        transaction.raise_(Transacted(user_id=user_id, amount=amount))
        return transaction


class Transacted(Event, part_of=Transaction):
    user_id: str | None = None
    amount: float | None = None
    at: datetime = field(default_factory=datetime.now)


class Balances(Projection):
    user_id: str = auto(identifier=True)
    name: str | None = None
    balance: float | None = None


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
            balance = Balances(
                user_id=event.user_id, name=event.name, balance=event.amount
            )
        current_domain.repository_for(Balances).add(balance)
