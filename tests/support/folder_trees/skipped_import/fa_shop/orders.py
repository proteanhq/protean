import fa_shop.venv.mod  # noqa: F401
from protean import Aggregate


class Order(Aggregate):
    name: str | None = None
