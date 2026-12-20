from protean.fields import String
from protean.fields.spec import field  # noqa: F401


class Order:
    name = String(max_length=5, required=True)
