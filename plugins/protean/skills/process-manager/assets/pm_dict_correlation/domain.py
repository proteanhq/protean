"""Correlate a process manager with events whose field names differ from its own.

Usage:
    from pm_dict_correlation.domain import PaymentReconciliationPM, domain

    with domain.domain_context():
        pm = PaymentReconciliationPM(order_id="ORD-001", status="pending")
"""

from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import Decimal, Identifier, String

domain = Domain(name="billing")


class ExternalPaymentReceived(Event, part_of="Invoice"):
    """The external payment provider received payment for an order."""

    ext_order_ref: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class ReconciliationCompleted(Event, part_of="Invoice"):
    """The external system confirmed the reconciliation of a payment."""

    ext_order_ref: Identifier(required=True)


class Invoice(Aggregate):
    """A billing record from the external billing system."""

    ext_order_ref: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class PaymentReconciliationPM(ProcessManager, stream_categories=["billing::invoice"]):
    """The reconciliation of one external payment with its order."""

    order_id: Identifier()
    amount: Decimal(precision=19, scale=4)
    status: String(default="pending")

    @handle(
        ExternalPaymentReceived,
        start=True,
        correlate={"order_id": "ext_order_ref"},
    )
    def on_payment_received(self, event: ExternalPaymentReceived) -> None:
        self.order_id = event.ext_order_ref
        self.amount = event.amount
        self.status = "received"

    @handle(
        ReconciliationCompleted,
        correlate={"order_id": "ext_order_ref"},
        end=True,
    )
    def on_reconciliation_completed(self, event: ReconciliationCompleted) -> None:
        self.status = "reconciled"


domain.init()
