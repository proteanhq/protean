from protean import Aggregate, Domain

domain = Domain(name="CreatingIdentitiesEarlyCarts")


# --8<-- [start:default-id]
class Cart(Aggregate):
    customer_id: str | None = None
    total: float | None = None


# --8<-- [end:default-id]

domain.init()

# --8<-- [start:default-id-usage]
with domain.domain_context():
    cart = Cart(customer_id="cust-789", total=149.99)
    print(cart.to_dict())  # "id" holds an auto-generated UUID
# --8<-- [end:default-id-usage]
