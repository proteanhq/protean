from fa_loose import Loose  # noqa: F401

from protean import Aggregate


class Invoice(Aggregate):
    number: str | None = None
