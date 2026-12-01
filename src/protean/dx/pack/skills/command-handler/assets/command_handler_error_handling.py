"""Log failed payment commands from a command handler's handle_error classmethod.

Usage:
    command = TransferFunds(
        transfer_id="TXF-001",
        from_account="ACC-001",
        to_account="ACC-002",
        amount=500.00,
    )
    domain.process(command, asynchronous=False)
"""

import logging

from protean import Domain, handle
from protean.fields import Decimal, Identifier, String

domain = Domain()

logger = logging.getLogger(__name__)


@domain.aggregate
class Payment:
    """A transfer of funds from one account to another."""

    payment_id: Identifier(identifier=True)
    from_account: String(required=True)
    to_account: String(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    status: String(default="pending")
    error_message: String()

    def execute(self):
        if self.amount <= 0:
            raise ValueError("Transfer amount must be positive")
        if self.from_account == self.to_account:
            raise ValueError("Cannot transfer to the same account")
        self.status = "completed"

    def mark_failed(self, reason: str):
        self.status = "failed"
        self.error_message = reason


@domain.command(part_of="Payment")
class TransferFunds:
    """A request to transfer funds between accounts."""

    transfer_id: Identifier(required=True)
    from_account: String(required=True)
    to_account: String(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.command_handler(part_of=Payment)
class PaymentCommandHandler:
    """Handles payment commands and logs the ones that fail."""

    @handle(TransferFunds)
    def handle_transfer(self, command: TransferFunds):
        payment = Payment(
            payment_id=command.transfer_id,
            from_account=command.from_account,
            to_account=command.to_account,
            amount=command.amount,
        )
        payment.execute()
        domain.repository_for(Payment).add(payment)
        return payment.payment_id

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        logger.error(
            "Payment command failed: %s (type: %s)",
            str(exc),
            type(exc).__name__,
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        transfer_cmd = TransferFunds(
            transfer_id="TXF-001",
            from_account="ACC-001",
            to_account="ACC-002",
            amount=500.00,
        )
        domain.process(transfer_cmd, asynchronous=False)
        print("Transfer completed successfully")

        bad_cmd = TransferFunds(
            transfer_id="TXF-002",
            from_account="ACC-001",
            to_account="ACC-001",
            amount=100.00,
        )
        try:
            domain.process(bad_cmd, asynchronous=False)
        except Exception as e:
            print(f"Transfer failed: {e}")
