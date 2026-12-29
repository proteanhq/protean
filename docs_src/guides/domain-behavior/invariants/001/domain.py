# --8<-- [start:account]
from protean import Aggregate, Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import Identifier, field

domain = Domain()


class Account(Aggregate):
    account_number: Identifier(required=True, unique=True)
    balance: float = 0.0
    status: str = field(choices=["ACTIVE", "FROZEN"], default="ACTIVE")

    @invariant.pre
    def account_must_be_active_to_transact(self):
        if self.status == "FROZEN":
            raise ValidationError({"_entity": ["Cannot modify a frozen account"]})

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance < 0:
            raise ValidationError({"_entity": ["Insufficient funds"]})

    def withdraw(self, amount: float):
        self.balance -= amount


# --8<-- [end:account]

domain.init()
