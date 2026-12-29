"""Enforce an Order's business rules with pre- and post-invariants (layer 3).

Usage:
    order = Order(
        order_id="ORD-001",
        customer_name="Jane Doe",
        status="draft",
        total_amount=Decimal("100"),
        items=[
            OrderItem(
                product_name="Widget", quantity=4, price=Decimal("10"), subtotal=Decimal("40")
            ),
            OrderItem(
                product_name="Gadget", quantity=3, price=Decimal("20"), subtotal=Decimal("60")
            ),
        ],
    )
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_id: str = field(identifier=True, max_length=20)
    customer_name: str = field(max_length=100)
    status: str = field(max_length=20, default="draft")
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    items: list["OrderItem"] = field(default_factory=list)

    @invariant.post
    def total_must_equal_sum_of_items(self):
        if self.items:
            expected = sum(item.subtotal for item in self.items)
            if self.total_amount != expected:
                raise ValidationError(
                    {
                        "_entity": [
                            f"Total amount ({self.total_amount}) must equal "
                            f"sum of item subtotals ({expected})"
                        ]
                    }
                )

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status in ("placed", "shipped") and not self.items:
            raise ValidationError(
                {"items": ["Order must have at least one item when placed"]}
            )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == "shipped":
            raise ValidationError({"_entity": ["Cannot modify a shipped order"]})

    def place(self):
        self.status = "placed"

    def ship(self):
        self.status = "shipped"


class OrderItem(Entity, part_of="Order"):
    """One product line on an order."""

    product_name: str = field(max_length=100)
    quantity: int
    price: Decimal = field(precision=19, scale=4)
    subtotal: Decimal = field(precision=19, scale=4)

    @invariant.post
    def quantity_must_be_positive(self):
        if self.quantity <= 0:
            raise ValidationError({"quantity": ["Quantity must be positive"]})

    @invariant.post
    def subtotal_must_match_quantity_times_price(self):
        expected = self.quantity * self.price
        if self.subtotal != expected:
            raise ValidationError(
                {
                    "subtotal": [
                        f"Subtotal ({self.subtotal}) must equal "
                        f"quantity ({self.quantity}) x price ({self.price}) = {expected}"
                    ]
                }
            )


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            order_id="ORD-001",
            customer_name="Jane Doe",
            status="draft",
            total_amount=Decimal("100"),
            items=[
                OrderItem(
                    product_name="Widget",
                    quantity=4,
                    price=Decimal("10"),
                    subtotal=Decimal("40"),
                ),
                OrderItem(
                    product_name="Gadget",
                    quantity=3,
                    price=Decimal("20"),
                    subtotal=Decimal("60"),
                ),
            ],
        )
        print(f"Order: {order.order_id}, Total: ${order.total_amount}")

        try:
            Order(
                order_id="ORD-002",
                customer_name="Bad Total",
                total_amount=Decimal("999"),
                items=[
                    OrderItem(
                        product_name="Widget",
                        quantity=2,
                        price=Decimal("10"),
                        subtotal=Decimal("20"),
                    ),
                ],
            )
        except ValidationError as e:
            print(f"Total mismatch: {e}")

        try:
            Order(
                order_id="ORD-003",
                customer_name="Bad Quantity",
                total_amount=Decimal("0"),
                items=[
                    OrderItem(
                        product_name="Widget",
                        quantity=0,
                        price=Decimal("10"),
                        subtotal=Decimal("0"),
                    ),
                ],
            )
        except ValidationError as e:
            print(f"Bad quantity: {e}")
