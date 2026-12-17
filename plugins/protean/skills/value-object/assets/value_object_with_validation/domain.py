"""Check an email address with a custom field validator in a value object.

Usage:
    python value_object_with_validation/domain.py
"""

from protean import Aggregate, Domain, ValueObject
from protean.exceptions import ValidationError
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class EmailValidator:
    """Custom validator for email address format."""

    def __init__(self):
        self.error = "Invalid email address"

    def __call__(self, value: str):
        if (
            value.count("@") != 1
            or value.startswith("@")
            or value.startswith(".")
            or value.endswith("@")
            or value.endswith(".")
            or ".." in value
            or len(value.split("@")[0]) > 64
            or any(len(label) > 63 for label in value.split("@")[1].split("."))
            or not all(
                label[0].isalnum()
                and label[-1].isalnum()
                and all(c.isalnum() or c == "-" for c in label)
                for label in value.split("@")[1].split(".")
            )
            or not all(c.isprintable() and not c.isspace() for c in value)
        ):
            raise ValidationError(self.error)


class Email(ValueObject):
    """The address a person receives email at."""

    address: String(max_length=254, required=True, validators=[EmailValidator()])


class User(Aggregate):
    """A person who signs in to the application."""

    email = ValueObjectField(Email, required=True)
    name: String(max_length=100, required=True)
    timezone: String(max_length=50)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        email1 = Email(address="john.doe@example.com")
        print(f"Valid email: {email1.address}")

        user = User(
            email=Email(address="jane.smith@company.io"),
            name="Jane Smith",
            timezone="America/New_York",
        )
        print(f"User: {user.name}, Email: {user.email.address}")

        user2 = User(email_address="bob.jones@test.org", name="Bob Jones")
        print(f"User 2: {user2.name}, Email: {user2.email.address}")

        invalid_emails = [
            "john.doe",  # Missing @
            "@example.com",  # Starts with @
            "john.doe@",  # Ends with @
            "john..doe@example.com",  # Consecutive dots
            "a" * 65 + "@example.com",  # Local part too long
        ]

        print("\nTesting invalid emails:")
        for invalid in invalid_emails:
            try:
                Email(address=invalid)
                print(f"  '{invalid}' - Should have failed!")
            except ValidationError as e:
                print(f"  '{invalid}' - Correctly rejected: {e}")
