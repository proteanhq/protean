import fa_outside.audit_handler  # noqa: F401

from protean import Aggregate


class Order(Aggregate):
    name: str | None = None
