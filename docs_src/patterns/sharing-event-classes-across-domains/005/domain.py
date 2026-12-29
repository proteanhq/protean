from protean import Domain, Event

# --8<-- [start:external_event]

fulfillment_domain = Domain(name="Fulfillment")


# Fulfillment domain's own class, not imported from Billing
class PaymentReceived(Event):
    payment_id: str
    order_id: str
    amount: float | None = None


# Register with the type string the Billing domain publishes
fulfillment_domain.register_external_event(
    PaymentReceived, "Billing.PaymentReceived.v1"
)
# --8<-- [end:external_event]

fulfillment_domain.init()
