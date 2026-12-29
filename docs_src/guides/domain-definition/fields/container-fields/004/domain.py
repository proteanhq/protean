# --8<-- [start:full]
from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import HasOne, field

domain = Domain()


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)
    state: str | None = field(max_length=25, default=None)
    country: str | None = field(max_length=25, default=None)


class Customer(Entity, part_of="Order"):
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    addresses: list[Address] = field(default_factory=list)


class Order(Aggregate):
    customer = HasOne(Customer)


# --8<-- [end:full]
# --8<-- [start:add_address]
def add_address(order_id: str, address: Address) -> Order:
    repository = domain.repository_for(Order)
    order = repository.get(order_id)
    order.customer.addresses.append(address)
    repository.add(order)
    return order


# --8<-- [end:add_address]

domain.init()
