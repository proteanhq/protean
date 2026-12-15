import protean
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="app")
domain.config["lint"] = {"check_adapter_calls": True}


# --8<-- [start:suppressed]
class Order(Aggregate, suppress_checks=["ADAPTER_CALL_IN_DOMAIN"]):
    name = String(max_length=50)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})


# --8<-- [end:suppressed]

domain.init()
