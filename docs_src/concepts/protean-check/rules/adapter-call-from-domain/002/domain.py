from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="app")
domain.config["lint"] = {"check_adapter_calls": True}


# --8<-- [start:compliant]
class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def total(self):
        return self._dao.filter(name="x")  # self-rooted -> no finding


# --8<-- [end:compliant]

domain.init()
