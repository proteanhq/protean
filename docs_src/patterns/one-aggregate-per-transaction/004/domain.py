from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    DomainService,
    Event,
    current_domain,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto

domain = Domain(name="OneAggregatePerTransactionEligibility")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


# --8<-- [start:credit_policy]
type CreditPolicyId = str


class CreditPolicy(Aggregate):
    policy_id: CreditPolicyId = auto(identifier=True)
    max_transfer_amount: float


# --8<-- [end:credit_policy]


type AccountId = str


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    balance: float = 0.0
    overdraft_limit: float = 0.0
    is_frozen: bool = False
    credit_policy_id: CreditPolicyId

    def debit(self, amount, transfer_id, target_account_id):
        self.balance -= amount
        self.raise_(
            MoneyDebited(
                account_id=self.account_id,
                amount=amount,
                transfer_id=transfer_id,
                target_account_id=target_account_id,
            )
        )


class MoneyDebited(Event, part_of=Account):
    account_id: AccountId
    amount: float
    transfer_id: str
    target_account_id: AccountId


class TransferMoney(Command, part_of=Account):
    transfer_id: str
    from_account_id: AccountId
    to_account_id: AccountId
    amount: float


# --8<-- [start:domain_service]
class TransferEligibilityService(DomainService, part_of=[Account, CreditPolicy]):
    """Validates whether a transfer is allowed based on account state
    and credit policies. Does NOT modify any aggregates."""

    @classmethod
    def validate_transfer(cls, source_account, credit_policy, amount):
        if source_account.is_frozen:
            raise ValidationError({"account": ["Source account is frozen"]})

        if amount > credit_policy.max_transfer_amount:
            raise ValidationError(
                {
                    "amount": [
                        f"Transfer exceeds maximum of {credit_policy.max_transfer_amount}"
                    ]
                }
            )

        if source_account.balance - amount < -source_account.overdraft_limit:
            raise ValidationError({"balance": ["Insufficient funds"]})


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(TransferMoney)
    def transfer(self, command: TransferMoney):
        repo = current_domain.repository_for(Account)
        source = repo.get(command.from_account_id)

        policy_repo = current_domain.repository_for(CreditPolicy)
        policy = policy_repo.get(source.credit_policy_id)

        # Domain service validates using both aggregates
        TransferEligibilityService.validate_transfer(
            source,
            policy,
            command.amount,
        )

        # But only the source account is modified
        source.debit(
            command.amount,
            transfer_id=command.transfer_id,
            target_account_id=command.to_account_id,
        )
        repo.add(source)


# --8<-- [end:domain_service]

domain.init()
