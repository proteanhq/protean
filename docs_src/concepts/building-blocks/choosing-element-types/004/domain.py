from protean import Aggregate, Domain

domain = Domain(name="ChoosingElementsPrimitiveObsession")


# --8<-- [start:primitive_obsession]
# ❌ Bad: Using primitives instead of value objects
class User(Aggregate):
    email: str | None = None  # Should be a value object: Email
    phone: str | None = None  # Should be a value object: Phone
    address_line1: str | None = None  # Should be a value object: Address
    address_line2: str | None = None
    city: str | None = None
    postal_code: str | None = None


# --8<-- [end:primitive_obsession]

domain.init()
