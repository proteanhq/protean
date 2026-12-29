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
from decimal import Decimal

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field

domain = Domain()

logger = logging.getLogger(__name__)


class Payment(Aggregate):
    """A transfer of funds from one account to another."""

    payment_id: str = auto(identifier=True)
    from_account: str = field(max_length=100)
    to_account: str = field(max_length=100)
    amount: Decimal = field(precision=19, scale=4)
    status: str = field(max_length=20, default="pending")
    error_message: str | None = field(max_length=500, default=None)

    def execute(self):
        if self.amount <= 0:
            raise ValueError("Transfer amount must be positive")
        if self.from_account == self.to_account:
            raise ValueError("Cannot transfer to the same account")
        self.status = "completed"

    def mark_failed(self, reason: str):
        self.status = "failed"
        self.error_message = reason


class TransferFunds(Command, part_of="Payment"):
    """A request to transfer funds between accounts."""

    transfer_id: str
    from_account: str = field(max_length=100)
    to_account: str = field(max_length=100)
    amount: Decimal = field(precision=19, scale=4)


class PaymentCommandHandler(CommandHandler, part_of=Payment):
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


domain.init()


if __name__ == "__main__":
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
