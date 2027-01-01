# --8<-- [start:full]
# --8<-- [start:imports]
from enum import Enum

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import auto, field

# --8<-- [end:imports]
domain = Domain()


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    zip_code: str = field(max_length=20)
    country: str = field(max_length=50, default="US")


type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None


# --8<-- [start:order_with_status]
class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


# --8<-- [start:order_aggregate]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    customer_email: str = field(max_length=254)
    shipping_address: Address
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)


# --8<-- [end:order_aggregate]
# --8<-- [end:order_with_status]


# --8<-- [start:order_item_entity]
type OrderItemId = str


class OrderItem(Entity, part_of=Order):
    order_item_id: OrderItemId = auto(identifier=True)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price: Money


# --8<-- [end:order_item_entity]


domain.init()


# --8<-- [start:usage]
if __name__ == "__main__":
    with domain.domain_context():
        # --8<-- [start:create_order]
        repo = domain.repository_for(Order)

        # Create an order with items
        order = Order(
            customer_name="Alice Johnson",
            customer_email="alice@example.com",
            shipping_address=Address(
                street="456 Oak Ave",
                city="Portland",
                state="OR",
                zip_code="97201",
            ),
            items=[
                OrderItem(
                    book_title="The Great Gatsby",
                    quantity=1,
                    unit_price=Money(amount=12.99),
                ),
                OrderItem(
                    book_title="Brave New World",
                    quantity=2,
                    unit_price=Money(amount=14.99),
                ),
            ],
        )

        print(f"Order for: {order.customer_name}")
        print(f"Status: {order.status.value}")
        print(f"Ship to: {order.shipping_address.city}, {order.shipping_address.state}")
        print(f"Items ({len(order.items)}):")
        for item in order.items:
            print(f"  - {item.book_title} x{item.quantity} @ ${item.unit_price.amount}")
            print(f"    Item ID: {item.order_item_id}")
        # --8<-- [end:create_order]

        # Persist the entire aggregate (order + items together)
        repo.add(order)

        # Retrieve and verify
        saved_order = repo.get(order.order_id)
        print(f"\nRetrieved order: {saved_order.customer_name}")
        print(f"Items: {len(saved_order.items)}")

        # --8<-- [start:add_items]
        # Add another item to the order
        saved_order.items.append(
            OrderItem(
                book_title="Sapiens",
                quantity=1,
                unit_price=Money(amount=18.99),
            )
        )
        repo.add(saved_order)

        # Verify the update
        updated = repo.get(order.order_id)
        print(f"After adding item: {len(updated.items)} items")

        # Verify
        assert updated.customer_name == "Alice Johnson"
        assert len(updated.items) == 3
        assert updated.shipping_address.city == "Portland"
        print("\nAll checks passed!")
        # --8<-- [end:add_items]
# --8<-- [end:usage]
# --8<-- [end:full]
