from protean import Aggregate, Command, Event, ValueObject
from protean.fields import Float, Identifier, String
from protean.utils.reflection import declared_fields, id_field


class Balance(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Float(required=True)


class User(Aggregate):
    name: String()


class Account(Aggregate):
    account_id: String(identifier=True)


class Register(Command):
    user_id: Identifier(identifier=True)


class SendEmail(Command):
    email: String()


class Registered(Event):
    user_id: Identifier(identifier=True)


class EmailSent(Event):
    email: String()


def test_id_field_values():
    assert id_field(Balance) is None
    assert id_field(User) is declared_fields(User)["id"]
    assert id_field(Account) is declared_fields(Account)["account_id"]
    assert id_field(Registered) is declared_fields(Registered)["user_id"]
    assert id_field(EmailSent) is None
    assert id_field(Register) is declared_fields(Register)["user_id"]
    assert id_field(SendEmail) is None
