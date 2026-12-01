"""Configure validator classes through constructor arguments and reuse them.

Usage:
    org = Organization(
        name="Acme Corp",
        corporate_email="hr@acme.com",
        support_email="help@acme.com",
    )
"""

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import Decimal, String

domain = Domain(__name__)


class AllowedDomainValidator:
    def __init__(self, allowed_domains):
        self.allowed_domains = [d.lower() for d in allowed_domains]
        self.error = f"Email must belong to one of: {', '.join(self.allowed_domains)}"

    def __call__(self, value):
        if "@" not in value:
            raise ValidationError("Invalid email format")
        domain_part = value.split("@")[-1].lower()
        if domain_part not in self.allowed_domains:
            raise ValidationError(self.error)


class LuhnValidator:
    def __init__(self, expected_length=None):
        self.expected_length = expected_length
        if expected_length:
            self.error = f"Invalid card number. Must be {expected_length} digits and pass Luhn check"
        else:
            self.error = "Invalid card number. Must pass Luhn check"

    def __call__(self, value):
        cleaned = value.replace(" ", "").replace("-", "")

        if not cleaned.isdigit():
            raise ValidationError(self.error)

        if self.expected_length and len(cleaned) != self.expected_length:
            raise ValidationError(self.error)

        digits = [int(d) for d in cleaned]
        odd_digits = digits[-1::-2]
        even_digits = digits[-2::-2]

        checksum = sum(odd_digits)
        for d in even_digits:
            doubled = d * 2
            checksum += doubled if doubled < 10 else doubled - 9

        if checksum % 10 != 0:
            raise ValidationError(self.error)


class StringLengthRangeValidator:
    def __init__(self, min_chars=None, max_chars=None, field_label="Value"):
        self.min_chars = min_chars
        self.max_chars = max_chars
        self.field_label = field_label

    def __call__(self, value):
        if self.min_chars is not None and len(value) < self.min_chars:
            raise ValidationError(
                f"{self.field_label} must be at least {self.min_chars} characters"
            )
        if self.max_chars is not None and len(value) > self.max_chars:
            raise ValidationError(
                f"{self.field_label} must be at most {self.max_chars} characters"
            )


corporate_validator = AllowedDomainValidator(["acme.com", "acme.io"])
partner_validator = AllowedDomainValidator(["partner.org", "vendor.net"])
visa_mc_validator = LuhnValidator(expected_length=16)
any_card_validator = LuhnValidator()


@domain.aggregate
class Organization:
    """A company with corporate, support and partner contact email addresses."""

    name: String(required=True, max_length=100)
    corporate_email: String(
        required=True,
        max_length=254,
        validators=[corporate_validator],
    )
    support_email: String(
        required=True,
        max_length=254,
        validators=[corporate_validator],
    )
    partner_contact_email: String(
        max_length=254,
        validators=[partner_validator],
    )


@domain.aggregate
class Payment:
    """A card payment with an amount and an optional description."""

    card_number: String(
        required=True,
        max_length=19,
        validators=[visa_mc_validator],
    )
    amount: Decimal(precision=19, scale=4, required=True)
    description: String(
        max_length=200,
        validators=[
            StringLengthRangeValidator(
                min_chars=5, max_chars=200, field_label="Description"
            )
        ],
    )


if __name__ == "__main__":
    domain.init(traverse=False)
    with domain.domain_context():
        org = Organization(
            name="Acme Corp",
            corporate_email="hr@acme.com",
            support_email="support@acme.io",
        )
        print(f"Organization: {org.name}")

        try:
            Organization(
                name="Bad Corp",
                corporate_email="hr@gmail.com",
                support_email="support@acme.com",
            )
        except ValidationError as e:
            print(f"Corporate email rejected: {e}")

        payment = Payment(
            card_number="4111111111111111",
            amount=99.99,
            description="Monthly subscription",
        )
        print(f"Payment: ${payment.amount}")

        try:
            Payment(
                card_number="4111111111111112",
                amount=50.0,
                description="Test payment",
            )
        except ValidationError as e:
            print(f"Card rejected: {e}")
