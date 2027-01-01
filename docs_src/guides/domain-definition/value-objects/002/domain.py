from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Stores")


# --8<-- [start:value_objects]
class GeoLocation(ValueObject):
    latitude: float
    longitude: float


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)
    location: GeoLocation | None = None


# --8<-- [end:value_objects]


# --8<-- [start:nested]
class Store(Aggregate):
    name: str | None = field(max_length=100, default=None)
    address: Address


domain.init()

with domain.domain_context():
    store = Store(
        name="Downtown",
        address=Address(
            street="123 Main St",
            city="Springfield",
            zip_code="62701",
            location=GeoLocation(latitude=39.78, longitude=-89.65),
        ),
    )
    assert store.address.location == GeoLocation(latitude=39.78, longitude=-89.65)
# --8<-- [end:nested]
