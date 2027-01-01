import protean
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="app")
domain.config["lint"] = {"check_adapter_calls": True}


# --8<-- [start:suppressed]
class Order(Aggregate, suppress_checks=["ADAPTER_CALL_IN_DOMAIN"]):
    name: str | None = field(max_length=50, default=None)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]


# --8<-- [end:suppressed]

domain.init()
