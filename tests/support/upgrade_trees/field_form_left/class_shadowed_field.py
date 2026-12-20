from protean import fields  # noqa: F401
from protean.fields import String  # noqa: F401


class CustomString:
    def __init__(self, **options):
        self.options = options


class Order:
    String = CustomString
    fields = None
    name = String(max_length=50)
    code = fields.String(max_length=5)
