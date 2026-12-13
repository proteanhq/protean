from protean.fields import Float, String, ValueObject
from shop.domain import shop


@shop.value_object
class Money:
    amount = Float()


@shop.aggregate
class Wallet:
    name = String()
    balance = ValueObject(Money)
