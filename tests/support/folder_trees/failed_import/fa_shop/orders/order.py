import fa_outside.audit_handler  # noqa: F401

from protean import Aggregate
from protean.fields import String


class Order(Aggregate):
    name = String()
