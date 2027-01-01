# --8<-- [start:flagged]
import protean
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="app")


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def provision(self):
        # calls protean.adapters.* -> ADAPTER_CALL_IN_DOMAIN
        return protean.adapters.broker.inline.InlineBroker("default", None, {})  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]


# --8<-- [end:flagged]


domain.config["lint"] = {"check_adapter_calls": True}

domain.init()
