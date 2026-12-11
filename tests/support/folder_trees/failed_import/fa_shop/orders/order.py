import fa_outside.audit_handler  # noqa: F401

from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Order(BaseAggregate):
    name = String()
