# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="Staffing")


class EmailDomainValidator:
    def __init__(self, allowed_domain: str):
        self.allowed_domain = allowed_domain

    def __call__(self, value: str) -> None:
        if not value.endswith(f"@{self.allowed_domain}"):
            raise ValidationError(f"Email does not belong to {self.allowed_domain}")


class Employee(Aggregate):
    email: str | None = field(
        validators=[EmailDomainValidator("mydomain.com")], default=None
    )


# --8<-- [end:aggregate]

domain.init()
