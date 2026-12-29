from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:aggregates]
class Order(Aggregate):
    customer_id: str  # References Customer aggregate
    items: list["OrderItem"] = field(default_factory=list)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: "Email | None" = None


class Email(ValueObject):
    address: str = field(max_length=254)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)


# --8<-- [end:aggregates]


# --8<-- [start:load]
domain.init()

with domain.domain_context():
    jane = Customer(name="Jane", email=Email(address="jane@example.com"))
    domain.repository_for(Customer).add(jane)
    order = Order(customer_id=jane.id)

    customer = domain.repository_for(Customer).get(order.customer_id)
# --8<-- [end:load]
