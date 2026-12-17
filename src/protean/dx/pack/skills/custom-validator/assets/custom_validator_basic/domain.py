"""Validate a phone number and a URL with custom validator classes.

Usage:
    phone = Phone(number="+1-555-123-4567")
    url = WebUrl(url="https://example.com")
    contact = Contact(name="Acme Corp", phone=phone, website=url)
"""

from protean import Aggregate, Domain, ValueObject
from protean.exceptions import ValidationError
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class PhoneValidator:
    def __init__(self):
        self.error = "Invalid phone number. Must start with + followed by 10-15 digits"

    def __call__(self, value):
        cleaned = (
            value.replace("-", "").replace(" ", "").replace("(", "").replace(")", "")
        )
        if not cleaned.startswith("+"):
            raise ValidationError(self.error)
        digits = cleaned[1:]
        if not digits.isdigit() or not (10 <= len(digits) <= 15):
            raise ValidationError(self.error)


class UrlValidator:
    VALID_SCHEMES = ("http://", "https://")

    def __init__(self):
        self.error = "Invalid URL. Must start with http:// or https://"

    def __call__(self, value):
        if not any(value.startswith(scheme) for scheme in self.VALID_SCHEMES):
            raise ValidationError(self.error)
        without_scheme = value.split("://", 1)[1]
        if not without_scheme or without_scheme.startswith("/"):
            raise ValidationError(self.error)
        domain_part = without_scheme.split("/")[0].split(":")[0]
        if "." not in domain_part:
            raise ValidationError(self.error)


class Phone(ValueObject):
    """A phone number of + and 10 to 15 digits, with optional separators."""

    number: String(required=True, max_length=20, validators=[PhoneValidator()])


class WebUrl(ValueObject):
    """An http or https URL whose host contains a dot."""

    url: String(required=True, max_length=2048, validators=[UrlValidator()])


class Contact(Aggregate):
    """A person or organization the business keeps contact details for."""

    name: String(required=True, max_length=100)
    phone = ValueObjectField(Phone, required=True)
    website = ValueObjectField(WebUrl)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        phone = Phone(number="+1-555-123-4567")
        print(f"Valid phone: {phone.number}")

        url = WebUrl(url="https://example.com/about")
        print(f"Valid URL: {url.url}")

        contact = Contact(name="Acme Corp", phone=phone, website=url)
        print(f"Contact: {contact.name}, Phone: {contact.phone.number}")

        try:
            Phone(number="555-1234")
        except ValidationError as e:
            print(f"Invalid phone rejected: {e}")

        try:
            WebUrl(url="ftp://files.example.com")
        except ValidationError as e:
            print(f"Invalid URL rejected: {e}")
