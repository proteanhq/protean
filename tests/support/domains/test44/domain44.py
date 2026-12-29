"""A domain whose value object defines ``__post_init__``.

``protean check`` reports POST_INIT_NEVER_CALLED for the value object. The
module also holds a plain dataclass with ``__post_init__``. The domain never
registers the dataclass, so the check does not report it.
"""

from dataclasses import dataclass

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain(name="TEST44")


@dataclass
class MailEnvelope:
    address: str

    def __post_init__(self) -> None:
        self.address = self.address.lower()


class EmailAddress(ValueObject):
    address: str | None = field(max_length=254, default=None)

    def __post_init__(self) -> None:
        if "@" not in self.address:
            raise ValueError("an email address needs an @")
