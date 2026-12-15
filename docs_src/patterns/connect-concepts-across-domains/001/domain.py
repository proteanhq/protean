from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import Auto, Identifier, String
from protean.utils.globals import current_domain

domain = Domain(name="Customers")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


# --8<-- [start:same-domain-events]
class CustomerRegistered(Event, part_of="Customer"):
    customer_id: Identifier(required=True)
    name: String(required=True)
    email: String(required=True)


class CustomerDeactivated(Event, part_of="Customer"):
    customer_id: Identifier(required=True)
    reason: String()


# --8<-- [end:same-domain-events]


# --8<-- [start:same-domain]
class Customer(Aggregate):
    """Authority for customer lifecycle."""

    customer_id: Auto(identifier=True)
    name: String(required=True)
    email: String(required=True)


class BillingAccount(Aggregate):
    """Billing context's local model of a customer."""

    account_id: Auto(identifier=True)
    customer_id: Identifier(required=True)  # Correlation ID
    email: String(required=True)
    account_status: String(default="ACTIVE")

    def suspend(self):
        self.account_status = "SUSPENDED"


class OpenBillingAccount(Command, part_of=BillingAccount):
    customer_id: Identifier(required=True)
    email: String(required=True)


class SuspendBillingAccount(Command, part_of=BillingAccount):
    customer_id: Identifier(required=True)


class CustomerLifecycleHandler(EventHandler, part_of=Customer):
    """Turns Customer lifecycle events into BillingAccount commands."""

    @handle(CustomerRegistered)
    def on_customer_registered(self, event: CustomerRegistered):
        current_domain.process(
            OpenBillingAccount(customer_id=event.customer_id, email=event.email)
        )

    @handle(CustomerDeactivated)
    def on_customer_deactivated(self, event: CustomerDeactivated):
        current_domain.process(SuspendBillingAccount(customer_id=event.customer_id))


class BillingAccountCommandHandler(CommandHandler, part_of=BillingAccount):
    @handle(OpenBillingAccount)
    def open_account(self, command: OpenBillingAccount):
        repo = current_domain.repository_for(BillingAccount)
        if repo.query.filter(customer_id=command.customer_id).all().total:
            return  # An account for this customer already exists

        repo.add(
            BillingAccount(
                customer_id=command.customer_id,  # Correlation
                email=command.email,
                account_status="ACTIVE",
            )
        )

    @handle(SuspendBillingAccount)
    def suspend_account(self, command: SuspendBillingAccount):
        repo = current_domain.repository_for(BillingAccount)
        account = repo.find_by(customer_id=command.customer_id)
        if account.account_status == "SUSPENDED":
            return  # Already suspended

        account.suspend()
        repo.add(account)


# --8<-- [end:same-domain]

domain.init()
