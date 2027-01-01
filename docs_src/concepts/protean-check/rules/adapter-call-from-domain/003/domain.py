import protean.adapters.broker.inline
from protean import Aggregate, Domain, current_domain
from protean.fields import field

domain = Domain(name="app")
domain.config["lint"] = {"check_adapter_calls": True}


# --8<-- [start:suppressed]
class Order(Aggregate, suppress_checks=["ADAPTER_CALL_IN_DOMAIN"]):
    name: str | None = field(max_length=50, default=None)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker(
            "default", current_domain, {}
        )


# --8<-- [end:suppressed]

domain.init()
