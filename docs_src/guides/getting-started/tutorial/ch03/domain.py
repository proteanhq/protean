# --8<-- [start:full]
# --8<-- [start:imports]
from enum import Enum

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import Float, HasMany, Integer, String, Text
from protean.fields import ValueObject as ValueObjectField

# --8<-- [end:imports]
domain = Domain()


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)


class Address(ValueObject):
    street: String(max_length=200, required=True)
    city: String(max_length=100, required=True)
    state: String(max_length=50)
    zip_code: String(max_length=20, required=True)
    country: String(max_length=50, default="US")


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)
    description: Text()


# --8<-- [start:order_with_status]
class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


# --8<-- [start:order_aggregate]
class Order(Aggregate):
    customer_name: String(max_length=150, required=True)
    customer_email: String(max_length=254, required=True)
    shipping_address = ValueObjectField(Address)
    status: String(
        max_length=20, choices=OrderStatus, default=OrderStatus.PENDING.value
    )
    items = HasMany("OrderItem")


# --8<-- [end:order_aggregate]
# --8<-- [end:order_with_status]


# --8<-- [start:order_item_entity]
class OrderItem(Entity, part_of=Order):
    book_title: String(max_length=200, required=True)
    quantity: Integer(required=True)
    unit_price = ValueObjectField(Money)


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
        print(f"Status: {order.status}")
        print(f"Ship to: {order.shipping_address.city}, {order.shipping_address.state}")
        print(f"Items ({len(order.items)}):")
        for item in order.items:
            print(f"  - {item.book_title} x{item.quantity} @ ${item.unit_price.amount}")
            print(f"    Item ID: {item.id}")
        # --8<-- [end:create_order]

        # Persist the entire aggregate (order + items together)
        repo.add(order)

        # Retrieve and verify
        saved_order = repo.get(order.id)
        print(f"\nRetrieved order: {saved_order.customer_name}")
        print(f"Items: {len(saved_order.items)}")

        # --8<-- [start:add_items]
        # Add another item to the order
        saved_order.add_items(
            OrderItem(
                book_title="Sapiens",
                quantity=1,
                unit_price=Money(amount=18.99),
            )
        )
        repo.add(saved_order)

        # Verify the update
        updated = repo.get(order.id)
        print(f"After adding item: {len(updated.items)} items")

        # Verify
        assert updated.customer_name == "Alice Johnson"
        assert len(updated.items) == 3
        assert updated.shipping_address.city == "Portland"
        print("\nAll checks passed!")
        # --8<-- [end:add_items]
# --8<-- [end:usage]
# --8<-- [end:full]
