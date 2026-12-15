import fa_shop.venv.mod  # noqa: F401
from protean import Aggregate
from protean.fields import String


class Order(Aggregate):
    name = String()
