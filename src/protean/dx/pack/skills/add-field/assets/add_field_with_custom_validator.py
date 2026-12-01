"""Add fields that check their values with custom validator classes.

Usage:
    python add_field_with_custom_validator.py
"""

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain()




class EmailValidator:
    """Check the basic shape of an email address.

    A production app uses an email validation library instead.
    """

    def __init__(self):
        self.message = "Invalid email address format"

    def __call__(self, value: str):
        if not value:
            raise ValidationError({"_entity": [self.message]})

        if (
            "@" not in value
            or value.startswith("@")
            or value.endswith("@")
            or value.count("@") != 1
        ):
            raise ValidationError({"_entity": [self.message]})

        local, domain = value.rsplit("@", 1)

        if not local or not domain or "." not in domain:
            raise ValidationError({"_entity": [self.message]})


class EmailDomainValidator:
    def __init__(self, allowed_domain: str):
        self.allowed_domain = allowed_domain
        self.message = f"Email must be from {allowed_domain}"

    def __call__(self, value: str):
        if not value.endswith(f"@{self.allowed_domain}"):
            raise ValidationError({"_entity": [self.message]})


class PhoneValidator:
    """Accept a 10-digit US number in any format, such as (555) 123-4567."""

    def __init__(self):
        self.message = "Invalid US phone number format"

    def __call__(self, value: str):
        if not value:
            return  # The field is optional.

        digits = "".join(c for c in value if c.isdigit())

        if len(digits) != 10:
            raise ValidationError({"_entity": ["Phone must be 10 digits"]})

        if digits[0] in ["0", "1"]:
            raise ValidationError({"_entity": ["Area code cannot start with 0 or 1"]})


class URLValidator:
    def __init__(self, require_https: bool = False):
        self.require_https = require_https
        self.message = "Invalid URL format"

    def __call__(self, value: str):
        if not value:
            return  # The field is optional.

        if self.require_https:
            if not value.startswith("https://"):
                raise ValidationError({"_entity": ["URL must use HTTPS"]})
        else:
            if not (value.startswith("http://") or value.startswith("https://")):
                raise ValidationError(
                    {"_entity": ["URL must start with http:// or https://"]}
                )

        if "." not in value.split("://")[1]:
            raise ValidationError({"_entity": [self.message]})


class SlugValidator:
    def __init__(self):
        self.message = "Slug must contain only lowercase letters, numbers, and hyphens"

    def __call__(self, value: str):
        if not value:
            raise ValidationError({"_entity": ["Slug is required"]})

        for char in value:
            if not (char.isalnum() or char == "-"):
                raise ValidationError({"_entity": [self.message]})

        if value.startswith("-") or value.endswith("-"):
            raise ValidationError({"_entity": ["Slug cannot start or end with hyphen"]})

        if "--" in value:
            raise ValidationError(
                {"_entity": ["Slug cannot contain consecutive hyphens"]}
            )

        if value != value.lower():
            raise ValidationError({"_entity": ["Slug must be lowercase"]})




@domain.aggregate
class Employee:
    """An employee with a company email address."""

    employee_id: String(required=True, max_length=50, identifier=True)
    name: String(required=True, max_length=100)
    email: String(
        required=True,
        max_length=254,
        validators=[
            EmailValidator(),
            EmailDomainValidator("company.com"),
        ],
    )
    phone: String(max_length=20, validators=[PhoneValidator()])


@domain.aggregate
class BlogPost:
    """A blog post with a URL slug and an optional author website."""

    title: String(required=True, max_length=200)
    slug: String(
        required=True, max_length=200, unique=True, validators=[SlugValidator()]
    )
    content: String(required=True, max_length=10000)
    author_website: String(
        max_length=255, validators=[URLValidator(require_https=True)]
    )


@domain.aggregate
class Customer:
    """A customer with checked contact details."""

    customer_id: String(required=True, max_length=50, identifier=True)
    name: String(required=True, max_length=100, min_length=2)
    email: String(required=True, max_length=254, validators=[EmailValidator()])
    phone: String(max_length=20, validators=[PhoneValidator()])
    website: String(max_length=255, validators=[URLValidator(require_https=False)])



if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        print("=" * 60)
        print("Custom Field Validators Demo")
        print("=" * 60)
        print()

        print("1. Creating valid employee:")
        try:
            employee = Employee(
                employee_id="EMP-001",
                name="John Doe",
                email="john.doe@company.com",
                phone="(555) 123-4567",
            )
            print(f"   ✓ Created: {employee.name}")
            print(f"     Email: {employee.email}")
            print(f"     Phone: {employee.phone}")
        except ValidationError as e:
            print(f"   ✗ Unexpected error: {e}")
        print()

        print("2. Testing invalid email domain:")
        try:
            invalid_employee = Employee(
                employee_id="EMP-002",
                name="Jane Smith",
                email="jane@gmail.com",
            )
            print("   ✗ Should have rejected non-company email!")
        except ValidationError:
            print("   ✓ Correctly rejected: Email must be from company.com")
        print()

        print("3. Testing invalid email format:")
        try:
            invalid_employee = Employee(
                employee_id="EMP-003",
                name="Bob Jones",
                email="not-an-email",
            )
            print("   ✗ Should have rejected invalid email!")
        except ValidationError:
            print("   ✓ Correctly rejected: Invalid email format")
        print()

        print("4. Creating valid blog post:")
        try:
            post = BlogPost(
                title="Getting Started with Protean",
                slug="getting-started-with-protean",
                content="Protean is a Python DDD framework...",
                author_website="https://example.com",
            )
            print(f"   ✓ Created: {post.title}")
            print(f"     Slug: {post.slug}")
            print(f"     Website: {post.author_website}")
        except ValidationError as e:
            print(f"   ✗ Unexpected error: {e}")
        print()

        print("5. Testing invalid slug formats:")

        invalid_slugs = [
            ("Getting-Started", "Contains uppercase"),
            ("getting--started", "Consecutive hyphens"),
            ("-getting-started", "Starts with hyphen"),
            ("getting_started", "Contains underscore"),
        ]

        for invalid_slug, reason in invalid_slugs:
            try:
                BlogPost(
                    title="Test Post",
                    slug=invalid_slug,
                    content="Test content",
                )
                print(f"   ✗ '{invalid_slug}' - Should have been rejected!")
            except ValidationError:
                print(f"   ✓ '{invalid_slug}' - Rejected ({reason})")
        print()

        print("6. Testing URL validation:")
        try:
            post = BlogPost(
                title="Test Post",
                slug="test-post",
                content="Test content",
                author_website="http://example.com",
            )
            print("   ✗ Should have rejected HTTP URL!")
        except ValidationError:
            print("   ✓ Correctly rejected: URL must use HTTPS")
        print()

        print("7. Creating customer with validated fields:")
        try:
            customer = Customer(
                customer_id="CUST-001",
                name="Alice Johnson",
                email="alice@example.com",
                phone="555-123-4567",
                website="https://alice-portfolio.com",
            )
            print(f"   ✓ Created: {customer.name}")
            print(f"     Email: {customer.email}")
            print(f"     Phone: {customer.phone}")
            print(f"     Website: {customer.website}")
        except ValidationError as e:
            print(f"   ✗ Unexpected error: {e}")
        print()

        print("8. Testing invalid phone numbers:")

        invalid_phones = [
            ("123", "Too short"),
            ("12345678901", "Too long"),
            ("0555123456", "Starts with 0"),
            ("1555123456", "Starts with 1"),
        ]

        for invalid_phone, reason in invalid_phones:
            try:
                Customer(
                    customer_id="CUST-999",
                    name="Test Customer",
                    email="test@example.com",
                    phone=invalid_phone,
                )
                print(f"   ✗ '{invalid_phone}' - Should have been rejected!")
            except ValidationError:
                print(f"   ✓ '{invalid_phone}' - Rejected ({reason})")

        print()
        print("=" * 60)
        print("Demo completed!")
        print("=" * 60)
