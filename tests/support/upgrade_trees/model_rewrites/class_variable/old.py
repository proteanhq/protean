# isort: skip_file
from typing import ClassVar

from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(max_length=50)

    def label(self) -> str:
        return f"{self.city}"


@d.aggregate
class Customer:
    kind: ClassVar[str] = "person"
    name = String(max_length=50, referenced_as="kind")
    title = String(max_length=50, referenced_as="home_label")
    home = ValueObject(Address)
