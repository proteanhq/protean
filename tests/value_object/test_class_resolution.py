from protean import Aggregate, ValueObject
from protean.fields import field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import declared_fields


class Account(Aggregate):
    balance: "Balance"
    kind: str = field(max_length=15)


class Balance(ValueObject):
    currency: str | None = field(max_length=3, default=None)
    amount: float | None = None


def test_value_object_class_resolution(test_domain):
    test_domain.register(Account)
    test_domain.register(Balance)

    # ``init`` resolves the class named by the string.
    test_domain.init(traverse=False)

    assert embedded_value_object_cls(declared_fields(Account)["balance"]) is Balance
