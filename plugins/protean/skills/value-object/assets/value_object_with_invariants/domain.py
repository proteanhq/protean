"""Enforce rules across a value object's fields with `@invariant.post`.

Usage:
    python value_object_with_invariants/domain.py
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Balance(ValueObject):
    """An amount of money held in one currency."""

    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    @invariant.post
    def check_balance_is_positive_if_currency_is_usd(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})


class DateRange(ValueObject):
    """A period between two dates."""

    # ISO date strings, which compare in date order.
    start_date: String(required=True)
    end_date: String(required=True)

    @invariant.post
    def end_date_must_be_after_start_date(self):
        if self.end_date < self.start_date:
            raise ValidationError(
                {"date_range": ["End date must be after or equal to start date"]}
            )


class DiscountPercentage(ValueObject):
    """A price reduction offered to a customer."""

    percentage: Float(required=True, min_value=0.0, max_value=100.0)
    customer_type: String(max_length=20, required=True)  # "regular" or "premium"

    @invariant.post
    def regular_customer_discount_limit(self):
        if self.customer_type == "regular" and self.percentage > 50:
            raise ValidationError(
                {"discount": ["Regular customers can only receive up to 50% discount"]}
            )


class Account(Aggregate):
    """A customer's account at the bank."""

    balance = ValueObjectField(Balance, required=True)
    name: String(max_length=50, required=True)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        bal1 = Balance(currency="USD", amount=D("100.00"))
        print(f"Valid USD balance: {bal1.currency} {bal1.amount}")

        bal2 = Balance(currency="EUR", amount=D("-50.00"))
        print(f"Valid EUR balance: {bal2.currency} {bal2.amount}")

        print("\nTrying to create negative USD balance:")
        try:
            Balance(currency="USD", amount=D("-100.00"))
            print("Should have failed!")
        except ValidationError as e:
            print(f"Invariant enforced: {e}")

        date_range1 = DateRange(start_date="2024-01-01", end_date="2024-12-31")
        print(f"\nValid date range: {date_range1.start_date} to {date_range1.end_date}")

        print("Trying to create invalid date range:")
        try:
            DateRange(start_date="2024-12-31", end_date="2024-01-01")
            print("Should have failed!")
        except ValidationError as e:
            print(f"Invariant enforced: {e}")

        discount1 = DiscountPercentage(percentage=30.0, customer_type="regular")
        print(f"\nValid regular customer discount: {discount1.percentage}%")

        discount2 = DiscountPercentage(percentage=75.0, customer_type="premium")
        print(f"Valid premium customer discount: {discount2.percentage}%")

        print("\nTrying to create high discount for regular customer:")
        try:
            DiscountPercentage(percentage=60.0, customer_type="regular")
            print("Should have failed!")
        except ValidationError as e:
            print(f"Invariant enforced: {e}")

        print("\nTrying to create out-of-range discount:")
        try:
            DiscountPercentage(percentage=150.0, customer_type="premium")
            print("Should have failed!")
        except ValidationError as e:
            print(f"Invariant enforced: {e}")

        account = Account(
            balance=Balance(currency="USD", amount=D("1000.00")), name="Checking"
        )
        print(f"\nAccount created: {account.name}, Balance: {account.balance.amount}")
