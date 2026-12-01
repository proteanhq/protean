"""Add value object fields to aggregates and to an entity.

Usage:
    python add_value_object_field.py
"""

from decimal import Decimal as D

from protean import Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, Identifier, Integer, String, ValueObject

domain = Domain()




@domain.value_object
class Money:
    """An amount in one currency."""

    amount: Decimal(required=True, precision=19, scale=4)
    currency: String(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def multiply(self, factor: D | int) -> "Money":
        amount = (self.amount * factor).quantize(D("0.0001"))
        return Money(amount=amount, currency=self.currency)

    def subtract(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot subtract {other.currency} from {self.currency}")
        return Money(amount=self.amount - other.amount, currency=self.currency)


@domain.value_object
class Address:
    """A postal address."""

    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(max_length=50, default="USA")

    @property
    def full_address(self) -> str:
        return f"{self.street}, {self.city}, {self.state} {self.postal_code}, {self.country}"


@domain.value_object
class Coordinates:
    """A point on the globe, in degrees of latitude and longitude."""

    latitude: Float(required=True, min_value=-90.0, max_value=90.0)
    longitude: Float(required=True, min_value=-180.0, max_value=180.0)


@domain.value_object
class DateRange:
    """A period from a start date to a later end date."""

    # Strings keep the example short. A real app uses Date.
    start_date: String(required=True)
    end_date: String(required=True)

    @invariant.post
    def end_must_be_after_start(self):
        if self.end_date <= self.start_date:
            raise ValidationError({"_entity": ["End date must be after start date"]})

    @property
    def duration_days(self) -> int:
        # A placeholder. A real app parses the dates and subtracts them.
        return 7




@domain.aggregate
class Order:
    """A customer order with its totals and addresses."""

    order_number: String(required=True, max_length=50, identifier=True)
    customer_id: Identifier(required=True)
    status: String(default="draft", choices=["draft", "placed", "shipped", "delivered"])

    total = ValueObject(Money, required=True)
    shipping_cost = ValueObject(Money, required=True)
    shipping_address = ValueObject(Address, required=True)
    billing_address = ValueObject(Address)

    @property
    def grand_total(self) -> Money:
        return self.total.add(self.shipping_cost)


@domain.aggregate
class Product:
    """A product with its price and warehouse location."""

    sku: String(required=True, max_length=50, identifier=True)
    name: String(required=True, max_length=200)
    price = ValueObject(Money, required=True)
    warehouse_location = ValueObject(Coordinates)

    def apply_discount(self, discount_percent: D):
        if not (0 <= discount_percent <= 100):
            raise ValueError("Discount must be between 0 and 100")

        discount_factor = 1 - (discount_percent / 100)
        self.price = self.price.multiply(discount_factor)


@domain.aggregate
class Event:
    """A scheduled event with its venue and dates."""

    event_id: String(required=True, max_length=50, identifier=True)
    name: String(required=True, max_length=200)
    location = ValueObject(Address, required=True)
    date_range = ValueObject(DateRange, required=True)




@domain.entity(part_of="Order")
class LineItem:
    """One product on an order, with its quantity and unit price."""

    product_id: Identifier(required=True)
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObject(Money, required=True)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)




if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        print("=" * 60)
        print("ValueObject Fields Demo")
        print("=" * 60)
        print()

        print("1. Initializing with Value Object Instances")
        print("-" * 60)

        order = Order(
            order_number="ORD-001",
            customer_id="CUST-123",
            total=Money(amount=D("150.00"), currency="USD"),
            shipping_cost=Money(amount=D("10.00"), currency="USD"),
            shipping_address=Address(
                street="123 Main St", city="New York", state="NY", postal_code="10001"
            ),
        )

        print(f"Order: {order.order_number}")
        print(f"Total: ${order.total.amount:.2f} {order.total.currency}")
        print(f"Shipping: ${order.shipping_cost.amount:.2f}")
        print(f"Address: {order.shipping_address.full_address}")
        print(f"Grand Total: ${order.grand_total.amount:.2f}")
        print()

        print("2. Initializing by Flattened Attributes")
        print("-" * 60)

        order2 = Order(
            order_number="ORD-002",
            customer_id="CUST-456",
            total_amount=D("200.00"),
            total_currency="USD",
            shipping_cost_amount=D("15.00"),
            shipping_cost_currency="USD",
            shipping_address_street="456 Oak Ave",
            shipping_address_city="Boston",
            shipping_address_state="MA",
            shipping_address_postal_code="02101",
            shipping_address_country="USA",
        )

        print(f"Order: {order2.order_number}")
        print(f"Total: ${order2.total.amount:.2f}")
        print(f"Address: {order2.shipping_address.full_address}")
        print()

        print("3. Value Object Immutability")
        print("-" * 60)

        product = Product(
            sku="PROD-001",
            name="Wireless Mouse",
            price=Money(amount=D("29.99"), currency="USD"),
            warehouse_location=Coordinates(latitude=40.7128, longitude=-74.0060),
        )

        print(f"Product: {product.name}")
        print(f"Original price: ${product.price.amount:.2f}")

        product.apply_discount(D("20"))
        print(f"After 20% discount: ${product.price.amount:.2f}")

        print("\nTrying to modify value object directly:")
        try:
            product.price.amount = D("50.00")
            print("  ERROR: Should have prevented modification!")
        except Exception:
            print("  ✓ Correctly prevented: Value objects are immutable")

        print("\nReplacing value object:")
        product.price = Money(amount=D("19.99"), currency="USD")
        print(f"  New price: ${product.price.amount:.2f}")
        print()

        print("4. Value Object Methods")
        print("-" * 60)

        price1 = Money(amount=D("100.00"), currency="USD")
        price2 = Money(amount=D("50.00"), currency="USD")

        total = price1.add(price2)
        print(f"${price1.amount:.2f} + ${price2.amount:.2f} = ${total.amount:.2f}")

        doubled = price1.multiply(2)
        print(f"${price1.amount:.2f} x 2 = ${doubled.amount:.2f}")

        difference = price1.subtract(price2)
        print(f"${price1.amount:.2f} - ${price2.amount:.2f} = ${difference.amount:.2f}")

        print("\nOriginal values unchanged:")
        print(f"  price1: ${price1.amount:.2f}")
        print(f"  price2: ${price2.amount:.2f}")
        print()

        print("5. Currency Validation")
        print("-" * 60)

        usd = Money(amount=D("100.00"), currency="USD")
        eur = Money(amount=D("100.00"), currency="EUR")

        try:
            mixed = usd.add(eur)
            print("  ERROR: Should have prevented currency mismatch!")
        except ValueError as e:
            print(f"  ✓ Correctly rejected: {e}")
        print()

        print("6. Optional Value Objects")
        print("-" * 60)

        order4 = Order(
            order_number="ORD-004",
            customer_id="CUST-999",
            total=Money(amount=D("100.00"), currency="USD"),
            shipping_cost=Money(amount=D("10.00"), currency="USD"),
            shipping_address=Address(
                street="789 Pine Rd", city="Seattle", state="WA", postal_code="98101"
            ),
        )

        print(f"Order: {order4.order_number}")
        print(f"Shipping: {order4.shipping_address.full_address}")
        print(
            f"Billing: {'Same as shipping' if not order4.billing_address else order4.billing_address.full_address}"
        )
        print()

        print("7. Value Objects with Validation")
        print("-" * 60)

        try:
            event = Event(
                event_id="EVT-001",
                name="Tech Conference",
                location=Address(
                    street="Convention Center",
                    city="San Francisco",
                    state="CA",
                    postal_code="94102",
                ),
                date_range=DateRange(start_date="2024-03-01", end_date="2024-03-03"),
            )
            print(f"✓ Event created: {event.name}")
            print(f"  Duration: {event.date_range.duration_days} days")
        except ValidationError as e:
            print(f"✗ Unexpected error: {e}")

        try:
            invalid_event = Event(
                event_id="EVT-002",
                name="Invalid Event",
                location=Address(
                    street="Test", city="Test", state="TE", postal_code="00000"
                ),
                date_range=DateRange(
                    start_date="2024-03-05",
                    end_date="2024-03-01",
                ),
            )
            print("✗ Should have rejected invalid date range!")
        except ValidationError:
            print("✓ Invalid date range correctly rejected")

        print()
        print("=" * 60)
        print("Demo completed!")
        print("=" * 60)
