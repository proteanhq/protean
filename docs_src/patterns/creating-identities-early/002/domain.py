from protean import Aggregate, Domain
from protean.fields import Float, Identifier

domain = Domain(name="CreatingIdentitiesEarlyCarts")


# --8<-- [start:default-id]
class Cart(Aggregate):
    customer_id: Identifier()
    total: Float()


# --8<-- [end:default-id]

domain.init()

# --8<-- [start:default-id-usage]
with domain.domain_context():
    cart = Cart(customer_id="cust-789", total=149.99)
    print(cart.id)  # Auto-generated UUID
# --8<-- [end:default-id-usage]
