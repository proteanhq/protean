"""Activate a Subscription when a Payment is confirmed, through a command.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(Subscription).add(
            Subscription(customer_id="CUST-1", plan_name="basic")
        )
        domain.process(
            ConfirmPayment(customer_id="CUST-1", amount=20.0, plan_name="pro")
        )
        # The subscription is now active on the "pro" plan.
"""

from protean import Domain, current_domain, handle
from protean.fields import Decimal, Identifier, List, String

domain = Domain(__name__)

# Both run in-process, as in a test. PaymentConfirmed reaches the event handler when the
# payment's unit of work commits. ActivateSubscription reaches its handler as soon as it
# is issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.command(part_of="Payment")
class ConfirmPayment:
    """A request to confirm a customer's payment for a plan."""

    customer_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    plan_name: String(required=True)


@domain.command(part_of="Subscription")
class ActivateSubscription:
    """A request to activate a customer's subscription for one confirmed payment."""

    payment_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    plan_name: String(required=True)


@domain.event(part_of="Payment")
class PaymentConfirmed:
    """Raised when a payment is confirmed."""

    payment_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    plan_name: String(required=True)


@domain.aggregate
class Payment:
    """A customer's payment for a subscription plan."""

    customer_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    plan_name: String(required=True)
    status: String(default="pending")

    @classmethod
    def confirm(cls, customer_id, amount, plan_name):
        payment = cls(
            customer_id=customer_id,
            amount=amount,
            plan_name=plan_name,
            status="confirmed",
        )
        payment.raise_(
            PaymentConfirmed(
                payment_id=payment.id,
                customer_id=customer_id,
                amount=amount,
                plan_name=plan_name,
            )
        )
        return payment


@domain.aggregate
class Subscription:
    """A customer's plan, with the ids of the payments already applied to it."""

    customer_id: Identifier(required=True)
    plan_name: String(required=True)
    status: String(default="inactive")
    applied_payment_ids: List(content_type=String)

    def activate(self, payment_id, plan_name):
        self.plan_name = plan_name
        self.status = "active"
        self.applied_payment_ids = [*self.applied_payment_ids, payment_id]


@domain.command_handler(part_of=Payment)
class PaymentCommandHandler:
    """Handles the commands that change a Payment."""

    @handle(ConfirmPayment)
    def confirm_payment(self, command: ConfirmPayment):
        payment = Payment.confirm(
            command.customer_id, command.amount, command.plan_name
        )
        current_domain.repository_for(Payment).add(payment)


@domain.command_handler(part_of=Subscription)
class SubscriptionCommandHandler:
    """Handles the commands that change a Subscription."""

    @handle(ActivateSubscription)
    def activate_subscription(self, command: ActivateSubscription):
        repo = current_domain.repository_for(Subscription)
        subscription = repo.find_by(customer_id=command.customer_id)
        if command.payment_id in subscription.applied_payment_ids:
            # Already applied. The event handler reissues the command for a redelivered
            # PaymentConfirmed. If this handler applied it again, the subscription could
            # return to that payment's plan. This check does not order payments. An
            # older payment that arrives late for the first time still sets its plan.
            return
        subscription.activate(command.payment_id, command.plan_name)
        repo.add(subscription)


@domain.event_handler(part_of=Payment)
class SubscriptionSyncHandler:
    """Asks Subscription to activate for each confirmed payment."""

    @handle(PaymentConfirmed)
    def on_payment_confirmed(self, event: PaymentConfirmed):
        current_domain.process(
            ActivateSubscription(
                payment_id=event.payment_id,
                customer_id=event.customer_id,
                plan_name=event.plan_name,
            )
        )
