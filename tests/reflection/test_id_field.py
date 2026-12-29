from protean import Aggregate, Command, Event, ValueObject
from protean.fields import field
from protean.utils.reflection import declared_fields, id_field


class Balance(ValueObject):
    currency: str = field(max_length=3)
    amount: float


class User(Aggregate):
    name: str | None = None


class Account(Aggregate):
    account_id: str = field(identifier=True, max_length=255)


class Register(Command):
    user_id: str = field(identifier=True)


class SendEmail(Command):
    email: str | None = None


class Registered(Event):
    user_id: str = field(identifier=True)


class EmailSent(Event):
    email: str | None = None


def test_id_field_values():
    assert id_field(Balance) is None
    assert id_field(User) is declared_fields(User)["id"]
    assert id_field(Account) is declared_fields(Account)["account_id"]
    assert id_field(Registered) is declared_fields(Registered)["user_id"]
    assert id_field(EmailSent) is None
    assert id_field(Register) is declared_fields(Register)["user_id"]
    assert id_field(SendEmail) is None
