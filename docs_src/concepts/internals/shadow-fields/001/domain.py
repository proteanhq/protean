# ruff: noqa: B018
from protean import Aggregate, Domain, Entity, ValueObject

domain = Domain(name="ShadowFields")

# isort: split

# --8<-- [start:value_object]
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street: String(max_length=200)
    city: String(max_length=100)
    zip_code: String(max_length=10)


class Customer(Aggregate):
    name: String(max_length=100, required=True)
    billing_address: ValueObjectField(Address)


# --8<-- [end:value_object]


# --8<-- [start:reference]
from protean.fields import Reference, String


class Order(Aggregate):
    placed_by: String(max_length=100)


class LineItem(Entity, part_of="Order"):
    description: String(max_length=200)
    order = Reference("Order")


# --8<-- [end:reference]

domain.init()

# --8<-- [start:object_only]
with domain.domain_context():
    customer = Customer(
        name="Alice",
        billing_address=Address(street="123 Main", city="NYC", zip_code="10001"),
    )
customer.billing_address.city  # "NYC"
# Customer(name="Alice", billing_address_city="NYC") raises a ValidationError:
#   {"billing_address_city": ["Pass billing_address=Address(...) instead"]}
# customer.billing_address_city raises an AttributeError.
# --8<-- [end:object_only]

# --8<-- [start:assignment]
customer.billing_address = Address(street="456 Oak", city="LA", zip_code="90001")
# --8<-- [end:assignment]

# --8<-- [start:reference_access]
with domain.domain_context():
    line_item = LineItem(description="Pens", order_id="ord-1")
line_item.order_id  # "ord-1"
line_item.order_id = "ord-2"  # Updates the link, marks the entity as changed
# --8<-- [end:reference_access]

# --8<-- [start:attributes]
from protean.utils.reflection import attributes

attributes(Customer)
# Returns: {
#   "name": <ResolvedField for name>,
#   "id": <ResolvedField for id>,
#   "billing_address_street": <_ShadowField for street>,
#   "billing_address_city": <_ShadowField for city>,
#   "billing_address_zip_code": <_ShadowField for zip_code>,
#   "_version": <ResolvedField for _version>,
# }
# --8<-- [end:attributes]
