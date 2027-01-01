from protean import Domain, ValueObject, invariant
from protean.fields import field

domain = Domain(name="NestedValueObjects")


# --8<-- [start:nested]
from protean.exceptions import ValidationError


class GeoLocation(ValueObject):
    latitude: float
    longitude: float

    @invariant.post
    def coordinates_must_be_valid(self):
        if not (-90 <= self.latitude <= 90):
            raise ValidationError({"latitude": ["Latitude must be between -90 and 90"]})
        if not (-180 <= self.longitude <= 180):
            raise ValidationError(
                {"longitude": ["Longitude must be between -180 and 180"]}
            )


class Address(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str = field(max_length=2)
    location: GeoLocation | None = None  # Optional geo coordinates


# --8<-- [end:nested]

domain.init()
