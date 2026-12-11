from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.fields import Float, String, ValueObject
from protean.utils.reflection import declared_fields


class Account(BaseAggregate):
    balance = ValueObject("Balance", required=True)
    kind: String(max_length=15, required=True)


class Balance(BaseValueObject):
    currency: String(max_length=3)
    amount: Float()


def test_value_object_class_resolution(test_domain):
    test_domain.register(Account)
    test_domain.register(Balance)

    # ``init`` resolves the class named by the string.
    test_domain.init(traverse=False)

    assert declared_fields(Account)["balance"].value_object_cls == Balance
