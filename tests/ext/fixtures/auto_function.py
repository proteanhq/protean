"""Fixture: ``auto`` types a field as its annotation and supplies a default."""

from protean import Aggregate
from protean.fields import auto


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)


customer = Customer()
reveal_type(customer.customer_id)  # E: Revealed type is "builtins.str"
