# --8<-- [start:placement]
import pytest
from isolation_shop.domain import Order, OrderItem

from protean.exceptions import ValidationError


class TestOrderPlacement:
    def test_placing_a_draft_order(self):
        order = Order(
            customer_id="cust-123",
            status="draft",
            total=50.0,
        )
        order.items.append(
            OrderItem(
                product_id="prod-1",
                quantity=2,
                unit_price=25.0,
            )
        )

        order.place()

        assert order.status == "placed"
        assert order.placed_at is not None

    def test_placing_an_already_placed_order_fails(self):
        order = Order(
            customer_id="cust-123",
            status="placed",
            total=50.0,
            items=[OrderItem(product_id="prod-1", quantity=2, unit_price=25.0)],
        )

        with pytest.raises(ValidationError) as exc:
            order.place()

        assert "Only draft orders can be placed" in str(exc.value)
        assert order.status == "placed"  # State unchanged


# --8<-- [end:placement]

from isolation_shop.domain import domain


@pytest.fixture(autouse=True)
def _domain_context():
    with domain.domain_context():
        yield
