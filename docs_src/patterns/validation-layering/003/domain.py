# --8<-- [start:value_objects]
from datetime import date

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    DomainService,
    Entity,
    ValueObject,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="ValidationLayering")


class Email(ValueObject):
    address: str = field(max_length=254)

    @invariant.post
    def must_have_valid_format(self):
        if not self.address or "@" not in self.address:
            raise ValidationError({"address": ["Must be a valid email address"]})
        local, _, domain_part = self.address.partition("@")
        if not local or not domain_part or "." not in domain_part:
            raise ValidationError({"address": ["Must be a valid email address"]})


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Amount cannot be negative"]})

    @invariant.post
    def currency_must_be_valid(self):
        if self.currency not in {"USD", "EUR", "GBP", "JPY", "CAD"}:
            raise ValidationError({"currency": [f"Invalid currency: {self.currency}"]})


class DateRange(ValueObject):
    start_date: date
    end_date: date

    @invariant.post
    def end_must_be_after_start(self):
        if self.end_date <= self.start_date:
            raise ValidationError({"end_date": ["End date must be after start date"]})


# --8<-- [end:value_objects]

# --8<-- [start:aggregate]
from datetime import UTC, datetime


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: float = field(min_value=0.0)


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: Money | None = None
    discount: Money | None = None
    placed_at: datetime | None = None
    cancellation_reason: str | None = None

    @invariant.post
    def must_have_items_when_placed(self):
        """An order cannot be placed without items."""
        if self.status == "placed" and not self.items:
            raise ValidationError({"items": ["Order must have at least one item"]})

    @invariant.post
    def discount_cannot_exceed_total(self):
        """Discount cannot be larger than the order total."""
        if self.discount and self.total and self.discount.amount > self.total.amount:
            raise ValidationError({"discount": ["Discount cannot exceed order total"]})

    @invariant.post
    def total_must_match_items(self):
        """Order total must match sum of item totals."""
        if self.items and self.total:
            expected = sum(item.unit_price * item.quantity for item in self.items)
            if abs(self.total.amount - expected) > 0.01:
                raise ValidationError(
                    {
                        "total": [
                            (
                                f"Total {self.total.amount} does not match "
                                f"items total {expected}"
                            )
                        ]
                    }
                )

    def place(self):
        """State machine rule: only a draft order can be placed."""
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be placed"]})
        self.status = "placed"
        self.placed_at = datetime.now(UTC)

    def cancel(self, reason):
        """State machine rule: only a draft or placed order can be cancelled."""
        if self.status not in ("draft", "placed"):
            raise ValidationError(
                {"status": [f"Cannot cancel an order in '{self.status}' status"]}
            )
        self.status = "cancelled"
        self.cancellation_reason = reason


# --8<-- [end:aggregate]

# --8<-- [start:guards]
from datetime import timedelta
from typing import Any

from protean import current_domain, handle


class CancelOrder(Command, part_of=Order):
    order_id: OrderId
    cancelled_by: str
    cancelled_by_role: str
    reason: str | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)

        # Layer 4: Authorization check
        if (
            command.cancelled_by_role != "admin"
            and command.cancelled_by != order.customer_id
        ):
            raise ValidationError(
                {"authorization": ["Only the customer or an admin can cancel"]}
            )

        # Layer 4: Time-based business rule
        if order.placed_at and (
            datetime.now(UTC) - order.placed_at > timedelta(hours=24)
        ):
            raise ValidationError(
                {"timing": ["Orders cannot be cancelled after 24 hours"]}
            )

        # Delegate to aggregate method (which has its own Layer 3 invariants)
        order.cancel(command.reason)
        repo.add(order)


class Account(Aggregate):
    balance: float = 0.0
    is_frozen: bool = False


class CreditPolicy(Aggregate):
    max_single_transfer: float


class TransferValidationService(DomainService, part_of=[Account, CreditPolicy]):
    """Cross-aggregate validation that checks multiple aggregates."""

    @classmethod
    def validate_transfer(cls, source: Account, policy: CreditPolicy, amount: float):
        # Layer 4: Cross-aggregate business rule
        if amount > policy.max_single_transfer:
            raise ValidationError(
                {
                    "amount": [
                        f"Transfer exceeds policy limit of {policy.max_single_transfer}"
                    ]
                }
            )

        # Layer 4: External state check
        if source.is_frozen:
            raise ValidationError({"account": ["Source account is frozen"]})


# --8<-- [end:guards]

# --8<-- [start:command]


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    customer_id: str
    items: list[Any]
    total: float = field(min_value=0.0)
    currency: str = field(max_length=3)


# --8<-- [end:command]


# --8<-- [start:in_action]
class CustomerCredit(Aggregate):
    customer_id: str = auto(identifier=True)
    is_suspended: bool = False


def submit_order():
    # --- Layer 1: Field Constraints ---
    # Triggered at command construction
    command = PlaceOrder(
        order_id="ord-123",
        customer_id="cust-456",
        items=[{"product_id": "prod-1", "quantity": 2, "unit_price": 29.99}],
        total=59.98,
        currency="USD",
    )
    # If customer_id is missing → ValidationError (required field)
    # If total is negative → ValidationError (min_value constraint)
    # If currency is longer than 3 characters → ValidationError (max_length)

    current_domain.process(command, asynchronous=False)


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # --- Layer 4: Handler Guards ---
        # Check customer credit status (cross-aggregate)
        credit = current_domain.repository_for(CustomerCredit).get(command.customer_id)
        if credit.is_suspended:
            raise ValidationError({"credit": ["Customer credit is suspended"]})

        # --- Layer 2: Value Object Invariants ---
        # Triggered when constructing the Money value object
        total = Money(amount=command.total, currency=command.currency)
        # If currency is "XYZ" → ValidationError (invalid currency in Money VO)

        # --- Layer 3: Aggregate Invariants ---
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
            items=[OrderItem(**item) for item in command.items],
            total=total,
        )
        order.place()
        # @invariant.post checks: must have items, total must match items
        # If no items → ValidationError
        # If total doesn't match → ValidationError

        current_domain.repository_for(Order).add(order)


# --8<-- [end:in_action]
domain.init()
