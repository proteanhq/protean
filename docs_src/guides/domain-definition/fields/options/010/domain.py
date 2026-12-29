# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class EmailDomainValidator:
    def __init__(self, domain="example.com"):
        self.domain = domain
        self.message = f"Email does not belong to {self.domain}"

    def __call__(self, value: str) -> Any:
        if not value.endswith(self.domain):
            raise ValidationError(self.message)


class Employee(Aggregate):
    email: str = field(
        identifier=True,
        max_length=255,
        validators=[EmailDomainValidator("mydomain.com")],
    )


# --8<-- [end:full]

domain.init()
