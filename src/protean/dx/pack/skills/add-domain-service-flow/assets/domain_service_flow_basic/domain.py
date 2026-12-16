"""Transfer funds between two accounts with a domain service.

Usage:
    from domain_service_flow_basic.domain import Account, TransferFunds, domain

    with domain.domain_context():
        repo = domain.repository_for(Account)
        repo.add(Account(account_id="A-1", owner="Ann", balance=100.0))
        repo.add(Account(account_id="B-1", owner="Bob", balance=0.0))

        domain.process(
            TransferFunds(
                transfer_id="T-1",
                source_id="A-1",
                target_id="B-1",
                amount=40.0,
            )
        )
        # A-1 now holds 60.0 and B-1 holds 40.0.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    DomainService,
    Event,
    EventHandler,
    current_domain,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Decimal, Identifier, List, String

domain = Domain()

# Sync processing runs the whole transfer in this process. No broker or server is
# needed. The source account's unit of work delivers FundsDebited on commit.
# ``current_domain.process`` runs the CreditAccount handler immediately. A
# deployed domain keeps both settings asynchronous. The server then delivers the
# event and the command.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class TransferFunds(Command, part_of="Account"):
    """Move money from one account to another."""

    transfer_id: Identifier(required=True)
    source_id: Identifier(required=True)
    target_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class CreditAccount(Command, part_of="Account"):
    """Credit one account with the money from one transfer."""

    transfer_id: Identifier(required=True)
    account_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class FundsDebited(Event, part_of="Account"):
    """Raised when the source account is debited for a transfer."""

    transfer_id: Identifier(required=True)
    source_id: Identifier(required=True)
    target_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class Account(Aggregate):
    """A bank account."""

    account_id: Identifier(identifier=True)
    owner: String(required=True, max_length=100)
    balance: Decimal(precision=19, scale=4, default=0)
    # A transfer touches each account once, so one list records both the
    # debits and the credits.
    applied_transfer_ids: List(content_type=String)

    def debit_for_transfer(self, transfer_id, target_id, amount):
        self.balance -= amount
        self.applied_transfer_ids = [*self.applied_transfer_ids, transfer_id]
        self.raise_(
            FundsDebited(
                transfer_id=transfer_id,
                source_id=self.account_id,
                target_id=target_id,
                amount=amount,
            )
        )

    def credit_for_transfer(self, transfer_id, amount):
        self.balance += amount
        self.applied_transfer_ids = [*self.applied_transfer_ids, transfer_id]


class FundsTransferService(DomainService, part_of=[Account, Account]):
    """Debit the source account after checks against both accounts."""

    def __init__(self, source, target, transfer_id, amount):
        self.source = source
        self.target = target
        self.transfer_id = transfer_id
        self.amount = amount

    @invariant.pre
    def amount_must_be_positive(self):
        # Every comparison with NaN is False, so this form rejects NaN too.
        if not self.amount > 0:
            raise ValidationError({"_service": ["Transfer amount must be positive"]})

    @invariant.pre
    def source_must_have_sufficient_balance(self):
        if self.source.balance < self.amount:
            raise ValidationError({"_service": ["Insufficient balance for transfer"]})

    @invariant.pre
    def accounts_must_differ(self):
        if self.source.account_id == self.target.account_id:
            raise ValidationError(
                {"_service": ["Source and target must be different accounts"]}
            )

    def __call__(self):
        self.source.debit_for_transfer(
            self.transfer_id, self.target.account_id, self.amount
        )


class AccountCommandHandler(CommandHandler, part_of=Account):
    """Handles the commands that change an Account."""

    @handle(TransferFunds)
    def transfer(self, command: TransferFunds):
        repo = current_domain.repository_for(Account)
        source = repo.get(command.source_id)
        if command.transfer_id in source.applied_transfer_ids:
            # Already debited. Debiting again would take the money twice, even
            # when the repeat carries a different amount.
            return
        target = repo.get(command.target_id)

        FundsTransferService(source, target, command.transfer_id, command.amount)()

        repo.add(source)

    @handle(CreditAccount)
    def credit(self, command: CreditAccount):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        if command.transfer_id in account.applied_transfer_ids:
            # Already applied. A redelivered FundsDebited reissues CreditAccount,
            # and crediting again would pay the transfer twice.
            return
        account.credit_for_transfer(command.transfer_id, command.amount)
        repo.add(account)


class CreditTransferTarget(EventHandler, part_of=Account):
    """Issues CreditAccount for the destination after each debit."""

    @handle(FundsDebited)
    def on_funds_debited(self, event: FundsDebited):
        current_domain.process(
            CreditAccount(
                transfer_id=event.transfer_id,
                account_id=event.target_id,
                amount=event.amount,
            )
        )


domain.init()
