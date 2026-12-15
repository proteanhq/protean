from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import HasMany, Identifier, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Ordering")


# --8<-- [start:aggregates]
class Order(Aggregate):
    customer_id = Identifier(required=True)  # References Customer aggregate
    items = HasMany("OrderItem")


class Customer(Aggregate):
    name: String(max_length=100)
    email = ValueObjectField("Email")


class Email(ValueObject):
    address: String(max_length=254, required=True)


class OrderItem(Entity, part_of=Order):
    product_name: String(max_length=100)


# --8<-- [end:aggregates]


# --8<-- [start:load]
domain.init()

with domain.domain_context():
    jane = Customer(name="Jane", email=Email(address="jane@example.com"))
    domain.repository_for(Customer).add(jane)
    order = Order(customer_id=jane.id)

    customer = domain.repository_for(Customer).get(order.customer_id)
# --8<-- [end:load]
