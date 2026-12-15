from protean import Aggregate, Command, CommandHandler, Event, handle
from protean.fields import Auto, Identifier
from protean.utils.globals import g

# isort: split

# --8<-- [start:registration]
# domain.py -- register the enrichers from enrichers.py
from protean import Domain
from saasapp.enrichers import (
    audit_enricher,
    tenant_command_enricher,
    tenant_enricher,
)

domain = Domain(name="SaasApp")
domain.register_event_enricher(tenant_enricher)
domain.register_event_enricher(audit_enricher)
domain.register_command_enricher(tenant_command_enricher)
# --8<-- [end:registration]

domain.config["command_processing"] = "sync"


class Order(Aggregate):
    order_id: Auto(identifier=True)

    def cancel(self):
        self.raise_(OrderCancelled(order_id=self.order_id))


class OrderCancelled(Event, part_of=Order):
    order_id: Identifier(required=True)


class CancelOrder(Command, part_of=Order):
    order_id: Identifier(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CancelOrder)
    def cancel(self, command: CancelOrder):
        command_tenants.append(g.message_in_context.metadata.extensions)


command_tenants = []

domain.init()
