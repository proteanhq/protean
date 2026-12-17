"""Validate field formats with Protean's RegexValidator.

Usage:
    product = Product(
        sku="PRD-1234",
        name="Blue Widget",
        color_code="#FF5733",
        warehouse_postal_code=PostalCode(code="10001"),
    )
"""

from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from protean.fields.validators import RegexValidator

domain = Domain()


sku_validator = RegexValidator(
    regex=r"^[A-Z]{3}-\d{4}$",
    message="SKU must be in format XXX-9999 (3 uppercase letters, dash, 4 digits)",
)

hex_color_validator = RegexValidator(
    regex=r"^#[0-9A-Fa-f]{6}$",
    message="Color must be a valid hex code (e.g., #FF5733)",
)

us_postal_code_validator = RegexValidator(
    regex=r"^\d{5}(-\d{4})?$",
    message="Postal code must be 5 digits or 5+4 format (e.g., 10001 or 10001-1234)",
)

no_profanity_validator = RegexValidator(
    regex=r"(badword|offensive)",
    message="Content contains prohibited words",
    inverse_match=True,
)


class PostalCode(ValueObject):
    """A US postal code: five digits, or five plus four."""

    code: String(required=True, max_length=10, validators=[us_postal_code_validator])


class Product(Aggregate):
    """A product for sale."""

    sku: String(
        required=True,
        max_length=8,
        identifier=True,
        validators=[sku_validator],
    )
    name: String(required=True, max_length=200, validators=[no_profanity_validator])
    color_code: String(max_length=7, validators=[hex_color_validator])
    warehouse_postal_code = ValueObjectField(PostalCode)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        product = Product(
            sku="PRD-1234",
            name="Blue Widget",
            color_code="#FF5733",
            warehouse_postal_code=PostalCode(code="10001"),
        )
        print(f"Product: {product.sku} - {product.name}")

        try:
            Product(sku="invalid", name="Test")
        except Exception as e:
            print(f"Bad SKU: {e}")

        try:
            Product(sku="ABC-1234", name="Test", color_code="red")
        except Exception as e:
            print(f"Bad color: {e}")

        try:
            Product(sku="ABC-1234", name="This is a badword product")
        except Exception as e:
            print(f"Profanity rejected: {e}")
