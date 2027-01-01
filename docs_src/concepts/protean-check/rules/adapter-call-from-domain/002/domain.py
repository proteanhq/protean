from protean import Aggregate, Domain, Repository
from protean.fields import field

domain = Domain(name="app")
domain.config["lint"] = {"check_adapter_calls": True}


# --8<-- [start:compliant]
class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderRepository(Repository, part_of=Order):
    def named(self, name):
        return self.query.filter(name=name)  # self-rooted -> no finding


# --8<-- [end:compliant]

domain.init()
