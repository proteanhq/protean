"""Evolve event schemas with ``__version__`` and upcasters.

Usage:
    event = OrderPlaced(
        order_id="ORD-001",
        customer_id="CUST-123",
        placed_at=datetime.now(UTC),
        total=Money(amount=99.99, currency="USD"),
        items=[],
    )
    event._metadata.domain.version  # 3
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from protean import Aggregate, Domain, Event, Upcaster, ValueObject
from protean.fields import field

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")


class Order(Aggregate):
    """A customer order."""

    order_id: str = field(identifier=True, max_length=36)


class Product(Aggregate):
    """A product for sale."""

    product_id: str = field(identifier=True, max_length=36)


class User(Aggregate):
    """A registered user."""

    user_id: str = field(identifier=True, max_length=36)


class Account(Aggregate):
    """A user's account."""

    account_id: str = field(identifier=True, max_length=36)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    __version__ = 3

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime
    total: Money
    items: list[Any] = field(default_factory=list)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    """Give a version 1 payload the optional total."""

    def upcast(self, data: dict) -> dict:
        data.setdefault("total", None)
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    """Give a version 2 payload the required total and the new items list."""

    def upcast(self, data: dict) -> dict:
        if data.get("total") is None:
            data["total"] = {"amount": 0.0, "currency": "USD"}
        data.setdefault("items", [])
        return data


class PriceChanged(Event, part_of="Product"):
    """A product's price changed."""

    __version__ = 2

    product_id: str = field(identifier=True, max_length=36)
    old_price: Money
    new_price: Money
    changed_at: datetime


class UpcastPriceChangedV1ToV2(
    Upcaster,
    event_type=PriceChanged,
    from_version=1,
    to_version=2,
):
    """Turn the plain float prices of version 1 into Money in USD."""

    def upcast(self, data: dict) -> dict:
        data["old_price"] = {"amount": data["old_price"], "currency": "USD"}
        data["new_price"] = {"amount": data["new_price"], "currency": "USD"}
        return data


class UserRegistered(Event, part_of="User"):
    """A user registered."""

    __version__ = 1

    user_id: str = field(identifier=True, max_length=36)
    email: str = field(max_length=254)
    registered_at: datetime

    web_user_agent: str | None = field(max_length=500, default=None)
    web_ip_address: str | None = field(max_length=45, default=None)
    web_referral_source: str | None = field(max_length=100, default=None)


class AccountCreated(Event, part_of="Account"):
    """An account was created."""

    __version__ = 2

    account_id: str = field(identifier=True, max_length=36)
    email: str = field(max_length=254)  # Now the primary identifier
    created_at: datetime


class UpcastAccountCreatedV1ToV2(
    Upcaster,
    event_type=AccountCreated,
    from_version=1,
    to_version=2,
):
    """Drop the username that version 2 removed."""

    def upcast(self, data: dict) -> dict:
        data.pop("username", None)
        return data


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print("Event Versioning Examples\n")

        order = OrderPlaced(
            order_id="ORD-001",
            customer_id="CUST-123",
            placed_at=datetime.now(UTC),
            total=Money(amount=149.99, currency="USD"),
            items=[
                {"product_id": "PROD-001", "quantity": 2},
                {"product_id": "PROD-002", "quantity": 1},
            ],
        )

        print("OrderPlaced (current):")
        print(f"  Version: {order._metadata.domain.version}")
        print(f"  Type: {order._metadata.headers.type}")
        print(f"  Total: {order.total.amount} {order.total.currency}")

        v1_payload = {
            "order_id": "ORD-000",
            "customer_id": "CUST-123",
            "placed_at": datetime.now(UTC).isoformat(),
        }
        v2_payload = UpcastOrderPlacedV1ToV2().upcast(dict(v1_payload))
        v3_payload = UpcastOrderPlacedV2ToV3().upcast(v2_payload)
        old_order = OrderPlaced.from_dict(v3_payload)

        print("\nOrderPlaced v1 payload upcast to v3:")
        print(f"  Total (defaulted): {old_order.total.amount}")
        print(f"  Items (defaulted): {old_order.items}")

        old_price = UpcastPriceChangedV1ToV2().upcast(
            {
                "product_id": "PROD-100",
                "old_price": 29.99,
                "new_price": 24.99,
                "changed_at": datetime.now(UTC).isoformat(),
            }
        )
        price = PriceChanged.from_dict(old_price)

        print("\nPriceChanged v1 payload upcast to v2:")
        print(f"  New price: {price.new_price.amount} {price.new_price.currency}")

        basic = UserRegistered(
            user_id="USER-001",
            email="john@example.com",
            registered_at=datetime.now(UTC),
        )
        enriched = UserRegistered(
            user_id="USER-002",
            email="jane@example.com",
            registered_at=datetime.now(UTC),
            web_user_agent="Mozilla/5.0",
            web_ip_address="192.168.1.100",
            web_referral_source="google",
        )

        print("\nUserRegistered with enrichment (still v1):")
        print(f"  Basic: {basic.email}, IP: {basic.web_ip_address}")
        print(f"  Enriched: {enriched.email}, IP: {enriched.web_ip_address}")

        account = AccountCreated(
            **UpcastAccountCreatedV1ToV2().upcast(
                {
                    "account_id": "ACC-001",
                    "username": "jdoe",
                    "email": "jdoe@example.com",
                    "created_at": datetime.now(UTC).isoformat(),
                }
            )
        )

        print("\nAccountCreated v1 payload upcast to v2:")
        print(f"  Email: {account.email}")
