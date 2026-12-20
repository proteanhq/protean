from uuid import uuid4

from protean.fields import String

uuid4 = "x"  # noqa: F811


class Order:
    value = String(default=uuid4)
