import pytest

from protean import Aggregate, Domain, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(__name__)


class Balance(ValueObject, domain=domain):
    currency: String(max_length=3, required=True)
    amount: Float(required=True)


class Account(Aggregate, domain=domain):
    balance = ValueObjectField(Balance)
    name: String(max_length=30)


def test_value_objects_are_immutable():
    balance = Balance(currency="USD", amount=100.0)

    with pytest.raises(IncorrectUsageError) as exception:
        balance.currency = "INR"

    assert (
        str(exception.value)
        == "Value Objects are immutable and cannot be modified once created"
    )


def test_value_objects_can_be_switched():
    balance = Balance(currency="USD", amount=100.0)
    account = Account(balance=balance, name="John Doe")

    assert account.balance.currency == "USD"

    account.balance = Balance(currency="INR", amount=100.0)
    assert account.balance.currency == "INR"


def test_that_assigning_a_flattened_name_raises():
    balance = Balance(currency="USD", amount=100.0)
    account = Account(balance=balance, name="John Doe")

    with pytest.raises(ValidationError) as exc:
        account.balance_currency = "INR"

    assert exc.value.messages == {
        "balance_currency": ["Pass balance=Balance(...) instead"]
    }

    assert account.balance.currency == "USD"
