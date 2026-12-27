"""Fixture: @domain.aggregate injects BaseAggregate methods and auto-id."""

from protean.domain import Domain
from protean.fields import Identifier, String

domain = Domain(__file__, "TestDomain")


@domain.aggregate
class Customer:
    name = String(required=True)


customer = Customer(name="John")  # type: ignore[call-arg]
reveal_type(customer.id)  # E: Revealed type is "builtins.str"
reveal_type(customer.name)  # E: Revealed type is "builtins.str"
reveal_type(
    customer.to_dict
)  # E: Revealed type is "def () -> builtins.dict[builtins.str, Any]"
customer.raise_  # Should not error — method from BaseAggregate
customer._events  # Should not error — attribute from BaseEntity


# An abstract aggregate registered with a decorator still gets ``id`` at runtime.
@domain.aggregate(abstract=True)
class Named:
    name = String()


reveal_type(Named.id)  # E: Revealed type is "builtins.str"


# At runtime the annotation-only identifier is the only identity, so no ``id``.
@domain.aggregate
class Account:
    number: Identifier(identifier=True)


account = Account(number="1")
reveal_type(account.id)  # E: Revealed type is "Any"
Account(number="1", id="extra")  # E: Unexpected keyword argument "id"  [call-arg]
