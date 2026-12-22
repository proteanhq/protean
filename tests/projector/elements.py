from datetime import datetime

from protean import Aggregate, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import DateTime, Float, Identifier, String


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


class LoggedIn(Event, part_of=User):
    user_id: Identifier()


class LoggedOut(Event, part_of=User):
    user_id: Identifier()


class Token(Projection):
    key: Identifier(identifier=True)
    user_id: Identifier(required=True)
    email: String(required=True)


class FullUser(Projection):
    email: String(identifier=True)
    name: String()


class NewUserReport(Projection):
    email: String(identifier=True)
    name: String()
    registered_at: DateTime(default=datetime.now)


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
    user_id: Identifier()
    amount: Float()
    at: DateTime(default=datetime.now)

    @classmethod
    def transact(cls, user_id: Identifier, amount: float):
        transaction = cls(user_id=user_id, amount=amount)
        transaction.raise_(Transacted(user_id=user_id, amount=amount))
        return transaction


class Transacted(Event, part_of=Transaction):
    user_id: Identifier()
    amount: Float()
    at: DateTime(default=datetime.now)


class Balances(Projection):
    user_id: Identifier(identifier=True)
    name: String()
    balance: Float()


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
