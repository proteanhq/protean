# Domain Service Patterns

The examples on this page transfer money between two `Account` aggregates. They use these commands, events, and the aggregate:

```python
from decimal import Decimal


class TransferFunds(Command, part_of="Account"):
    transfer_id: str
    source_id: str
    target_id: str
    amount: Decimal = field(precision=19, scale=4)


class CreditAccount(Command, part_of="Account"):
    transfer_id: str
    account_id: str
    amount: Decimal = field(precision=19, scale=4)


class FundsDebited(Event, part_of="Account"):
    transfer_id: str
    source_id: str
    target_id: str
    amount: Decimal = field(precision=19, scale=4)


class Account(Aggregate):
    account_id: str = auto(identifier=True)
    balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
    applied_transfer_ids: list[str] = field(default_factory=list)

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
```

## Callable pattern (recommended)

```python
class FundsTransferService(DomainService, part_of=[Account, Account]):
    def __init__(self, source, target, transfer_id, amount):
        self.source = source
        self.target = target
        self.transfer_id = transfer_id
        self.amount = amount

    @invariant.pre
    def sufficient_balance(self):
        if self.source.balance < self.amount:
            raise ValidationError({"_service": ["Insufficient balance"]})

    @invariant.post
    def source_debited(self):
        if self.source.balance < 0:
            raise ValidationError({"_service": ["Source balance went negative"]})

    def __call__(self):
        # Change only the source. The target is credited through FundsDebited.
        self.source.debit_for_transfer(
            self.transfer_id, self.target.account_id, self.amount
        )
```

## Wiring into command handlers

Both accounts are `Account` aggregates, but they are still two aggregates, so the handler persists only the source:

```python
class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(TransferFunds)
    def handle_transfer(self, command):
        repo = current_domain.repository_for(Account)
        source = repo.get(command.source_id)
        if command.transfer_id in source.applied_transfer_ids:
            return  # already debited; debiting again would take the money twice
        target = repo.get(command.target_id)

        FundsTransferService(source, target, command.transfer_id, command.amount)()

        repo.add(source)

    @handle(CreditAccount)
    def handle_credit(self, command):
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        if command.transfer_id in account.applied_transfer_ids:
            return  # already applied; crediting again would pay twice
        account.credit_for_transfer(command.transfer_id, command.amount)
        repo.add(account)
```

## Changing the second aggregate through an event

The source account raises `FundsDebited`. An event handler in the Account cluster, which owns the event, issues `CreditAccount` for the destination. Both handlers above skip a transfer id the account has already applied. A repeated `TransferFunds` does not debit the source twice, and a redelivered event does not credit the destination twice.

```python
class CreditTransferTarget(EventHandler, part_of=Account):
    @handle(FundsDebited)
    def on_funds_debited(self, event):
        current_domain.process(
            CreditAccount(
                transfer_id=event.transfer_id,
                account_id=event.target_id,
                amount=event.amount,
            )
        )
```

The caller supplies `transfer_id` in the command. The source records it with the debit, and the event carries it to `CreditAccount`. A repeated command or a redelivered event then carries the same id, and the handler can tell it is a repeat. A `TransferFunds` that reuses the id with a different amount moves no money either. Each account checks only its own list, so the caller must give every transfer its own id. Never generate a fresh `uuid4()` in the event handler, because a redelivered event would then look like a new transfer.

## Usage

```python
from decimal import Decimal

domain.init()

with domain.domain_context():
    source = Account(account_id="A-1", balance=Decimal("100.00"))
    target = Account(account_id="B-1", balance=Decimal("0.00"))

    FundsTransferService(source, target, "T-1", Decimal("40.00"))()
    assert source.balance == Decimal("60.00")
    assert target.balance == Decimal("0.00")  # credited later, through the event
```
