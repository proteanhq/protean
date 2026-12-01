"""Enforce business rules on aggregates with pre and post invariants.

Usage:
    account = Account(account_number="ACC-001", balance="1000.00", overdraft_limit="100.00")
    account.withdraw("500.00")  # OK
    account.withdraw("700.00")  # Raises ValidationError
"""

from decimal import Decimal as D

from protean import Domain, atomic_change, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, String

domain = Domain()


class InvalidTransferException(Exception):
    """Raised when transfer violates business rules."""


@domain.aggregate
class Account:
    """A bank account that may overdraw up to its overdraft limit."""

    account_number: String(required=True, max_length=50, identifier=True)
    balance: Decimal(precision=19, scale=4, default=0)
    overdraft_limit: Decimal(precision=19, scale=4, default=0, min_value=0)
    status: String(max_length=20, default="active")

    @invariant.post
    def balance_must_be_above_overdraft_limit(self):
        if self.balance < -self.overdraft_limit:
            raise ValidationError(
                {
                    "_entity": [
                        f"Balance {self.balance} cannot be below "
                        f"overdraft limit -{self.overdraft_limit}"
                    ]
                }
            )

    @invariant.pre
    def account_must_be_active(self):
        if self.status != "active":
            raise ValidationError(
                {"status": [f"Cannot perform transactions on {self.status} account"]}
            )

    def deposit(self, amount):
        # Convert through str so that a float keeps its printed value.
        amount = D(str(amount))
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        self.balance += amount

    def withdraw(self, amount):
        # Convert through str so that a float keeps its printed value.
        amount = D(str(amount))
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        self.balance -= amount

    def close_account(self):
        if self.balance != 0:
            raise InvalidTransferException("Cannot close account with non-zero balance")
        self.status = "closed"


@domain.aggregate
class Warehouse:
    """A warehouse that receives, reserves and ships stock up to its capacity."""

    name: String(required=True, max_length=100)
    current_stock: Float(default=0.0, min_value=0.0)
    reserved_stock: Float(default=0.0, min_value=0.0)
    max_capacity: Float(required=True, min_value=0.0)

    @invariant.post
    def reserved_stock_cannot_exceed_current(self):
        if self.reserved_stock > self.current_stock:
            raise ValidationError(
                {
                    "_entity": [
                        f"Reserved stock {self.reserved_stock} exceeds "
                        f"current stock {self.current_stock}"
                    ]
                }
            )

    @invariant.post
    def total_stock_cannot_exceed_capacity(self):
        if self.current_stock > self.max_capacity:
            raise ValidationError(
                {
                    "_entity": [
                        f"Stock {self.current_stock} exceeds capacity {self.max_capacity}"
                    ]
                }
            )

    def receive_stock(self, quantity: float):
        if quantity <= 0:
            raise ValueError("Quantity must be positive")
        self.current_stock += quantity

    def reserve_stock(self, quantity: float):
        if quantity <= 0:
            raise ValueError("Quantity must be positive")
        available = self.current_stock - self.reserved_stock
        if quantity > available:
            raise ValueError(f"Cannot reserve {quantity}, only {available} available")
        self.reserved_stock += quantity

    def ship_stock(self, quantity: float):
        if quantity <= 0:
            raise ValueError("Quantity must be positive")
        if quantity > self.reserved_stock:
            raise ValueError(
                f"Cannot ship {quantity}, only {self.reserved_stock} reserved"
            )
        # Each assignment runs the post-invariants. Lowering current_stock
        # first would leave reserved_stock above it for a moment, so both
        # changes go in one atomic_change block and the checks run at the end.
        with atomic_change(self):
            self.current_stock -= quantity
            self.reserved_stock -= quantity


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        print("=== Account Example ===")

        account = Account(
            account_number="ACC-12345", balance="1000.00", overdraft_limit="200.00"
        )

        print(f"Initial balance: ${account.balance:.2f}")

        account.withdraw("500.00")
        print(f"After withdrawal of $500: ${account.balance:.2f}")

        account.withdraw("600.00")
        print(f"After withdrawal of $600: ${account.balance:.2f}")

        balance_before_failed_withdrawal = account.balance
        try:
            account.withdraw("200.00")
        except ValidationError as e:
            print(f"Failed: {dict(e.messages)}")

        print(
            f"Balance before failed withdrawal: ${balance_before_failed_withdrawal:.2f}"
        )
        print(f"Balance after failed withdrawal: ${account.balance:.2f}")

        print("\n=== Warehouse Example ===")

        warehouse = Warehouse(name="Main Warehouse", max_capacity=10000.0)

        print(f"Initial stock: {warehouse.current_stock}")

        warehouse.receive_stock(5000.0)
        print(f"After receiving 5000: {warehouse.current_stock}")

        warehouse.reserve_stock(2000.0)
        print(f"Reserved: {warehouse.reserved_stock}")

        warehouse.ship_stock(2000.0)
        print(
            f"After shipping: current={warehouse.current_stock}, reserved={warehouse.reserved_stock}"
        )

        try:
            warehouse.receive_stock(8000.0)
        except ValidationError as e:
            print(f"Failed: {dict(e.messages)}")
