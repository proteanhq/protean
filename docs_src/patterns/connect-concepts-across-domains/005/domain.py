from protean import Aggregate, Domain, Event, Projection, Projector
from protean.fields import auto, field

domain = Domain(name="CustomerViews")


type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str
    email: str


class CustomerRegistered(Event, part_of=Customer):
    customer_id: CustomerId
    name: str
    email: str


class BillingAccount(Aggregate):
    account_id: str = auto(identifier=True)
    customer_id: CustomerId


# --8<-- [start:dashboard]
from protean.core.projector import on
from protean.utils.globals import current_domain


class InvoiceIssued(Event, part_of=BillingAccount):
    invoice_id: str
    customer_id: CustomerId
    amount: float


class CustomerDashboard(Projection):
    """Read model combining data from Customer and BillingAccount."""

    customer_id: CustomerId = auto(identifier=True)
    name: str | None = None
    email: str | None = None
    account_status: str | None = None
    total_invoiced: float = 0.0
    invoice_ids: list[str] = field(default_factory=list)


class CustomerDashboardProjector(
    Projector,
    projector_for=CustomerDashboard,
    stream_categories=[
        Customer.meta_.stream_category,  # "<domain>::customer"
        BillingAccount.meta_.stream_category,  # "<domain>::billing_account"
    ],
):
    # Events can arrive more than once, so each handler skips a repeat
    @on(CustomerRegistered)
    def on_customer_registered(self, event: CustomerRegistered):
        repo = current_domain.repository_for(CustomerDashboard)
        if repo.query.filter(customer_id=event.customer_id).all().items:
            return

        dashboard = CustomerDashboard(
            customer_id=event.customer_id,
            name=event.name,
            email=event.email,
        )
        repo.add(dashboard)

    @on(InvoiceIssued)
    def on_invoice_issued(self, event: InvoiceIssued):
        repo = current_domain.repository_for(CustomerDashboard)
        dashboard = repo.get(event.customer_id)
        if event.invoice_id in dashboard.invoice_ids:
            return

        dashboard.total_invoiced += event.amount
        dashboard.invoice_ids = [*dashboard.invoice_ids, event.invoice_id]
        repo.add(dashboard)


# --8<-- [end:dashboard]

domain.init()
