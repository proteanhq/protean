"""Log a subscriber's failures with a `handle_error` classmethod.

Usage:
    domain.brokers["default"].publish(
        "inventory_updates",
        {"product_id": "PROD-001", "quantity_change": -5},
    )
"""

import logging

from protean import Domain
from protean.fields import Integer, String

domain = Domain()
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.aggregate
class Inventory:
    """The stock of one product in the warehouse."""

    product_id: String(identifier=True, required=True)
    product_name: String(required=True)
    quantity: Integer(default=0)

    def adjust_quantity(self, change: int):
        new_quantity = self.quantity + change
        if new_quantity < 0:
            raise ValueError(
                f"Cannot reduce stock below zero. Current: {self.quantity}, change: {change}"
            )
        self.quantity = new_quantity


@domain.subscriber(stream="inventory_updates")
class InventoryUpdateSubscriber:
    """Applies the stock changes that the warehouse system publishes."""

    def __call__(self, payload: dict) -> None:
        product_id = payload["product_id"]
        quantity_change = payload["quantity_change"]

        repo = domain.repository_for(Inventory)
        inventory = repo.get(product_id)
        inventory.adjust_quantity(quantity_change)
        repo.add(inventory)

        logger.info(
            "Inventory for %s adjusted by %d (new qty: %d)",
            product_id,
            quantity_change,
            inventory.quantity,
        )

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        product_id = message.get("product_id", "unknown") if message else "unknown"
        logger.error(
            "Inventory update failed for product %s: %s (type: %s)",
            product_id,
            str(exc),
            type(exc).__name__,
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        inventory = Inventory(
            product_id="PROD-001", product_name="Widget", quantity=100
        )
        domain.repository_for(Inventory).add(inventory)

        domain.brokers["default"].publish(
            "inventory_updates",
            {"product_id": "PROD-001", "quantity_change": -10},
        )

        updated = domain.repository_for(Inventory).get("PROD-001")
        print(f"After adjustment: quantity={updated.quantity}")
        assert updated.quantity == 90

        try:
            domain.brokers["default"].publish(
                "inventory_updates",
                {"product_id": "PROD-001", "quantity_change": -200},
            )
        except ValueError as e:
            print(f"Expected error: {e}")
            # Under sync message processing, publish() raises the error. The engine
            # calls handle_error only under async processing.
