"""Enforce value object rules with post-invariants (layer 2).

Usage:
    booking = Booking(
        booking_id="BK-001",
        dates=DateRange(start_date="2024-06-01", end_date="2024-06-15"),
        price=Money(amount=D("1500"), currency="USD"),
        location=GeoCoordinate(latitude=40.7128, longitude=-74.006),
    )
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()

VALID_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CAD", "AUD"}


class DateRange(ValueObject):
    """A period from a start date to a later end date."""

    # ISO dates (YYYY-MM-DD) sort correctly as strings.
    start_date: String(required=True, max_length=10)
    end_date: String(required=True, max_length=10)

    @invariant.post
    def end_must_be_after_start(self):
        if self.end_date <= self.start_date:
            raise ValidationError({"date_range": ["End date must be after start date"]})


class GeoCoordinate(ValueObject):
    """A point on the globe, in degrees of latitude and longitude."""

    latitude: Float(required=True)
    longitude: Float(required=True)

    @invariant.post
    def latitude_must_be_valid(self):
        if not (-90.0 <= self.latitude <= 90.0):
            raise ValidationError({"latitude": ["Latitude must be between -90 and 90"]})

    @invariant.post
    def longitude_must_be_valid(self):
        if not (-180.0 <= self.longitude <= 180.0):
            raise ValidationError(
                {"longitude": ["Longitude must be between -180 and 180"]}
            )


class Money(ValueObject):
    """An amount in one of the accepted ISO currencies."""

    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, min_length=3, required=True)

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Amount cannot be negative"]})

    @invariant.post
    def currency_must_be_valid_iso_code(self):
        if self.currency not in VALID_CURRENCIES:
            raise ValidationError(
                {
                    "currency": [
                        f"Unknown currency '{self.currency}'. Must be one of: {sorted(VALID_CURRENCIES)}"
                    ]
                }
            )


class Booking(Aggregate):
    """A customer's reservation of a place for a period."""

    booking_id: String(required=True, max_length=20, identifier=True)
    dates = ValueObjectField(DateRange, required=True)
    price = ValueObjectField(Money, required=True)
    location = ValueObjectField(GeoCoordinate)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        booking = Booking(
            booking_id="BK-001",
            dates=DateRange(start_date="2024-06-01", end_date="2024-06-15"),
            price=Money(amount=D("1500"), currency="USD"),
            location=GeoCoordinate(latitude=40.7128, longitude=-74.006),
        )
        print(f"Booking: {booking.booking_id}")

        try:
            DateRange(start_date="2024-12-31", end_date="2024-01-01")
        except ValidationError as e:
            print(f"Date invariant: {e}")

        try:
            Money(amount=D("-100"), currency="USD")
        except ValidationError as e:
            print(f"Money invariant: {e}")

        try:
            Money(amount=D("100"), currency="XYZ")
        except ValidationError as e:
            print(f"Currency invariant: {e}")

        try:
            GeoCoordinate(latitude=91.0, longitude=0.0)
        except ValidationError as e:
            print(f"Coordinate invariant: {e}")
