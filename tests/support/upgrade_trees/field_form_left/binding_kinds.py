import uuid

from protean.fields import String

try:
    import json  # noqa: F401
except ImportError as error:
    FAILURE = error

match uuid.NAMESPACE_DNS:
    case [*rest]:
        pass
    case {**extra}:
        pass
    case found:
        pass


class Order:
    token = String(max_length=36, default=uuid.UUID)
