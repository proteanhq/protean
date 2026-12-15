from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Float, Identifier, String

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: String(required=True)


# --8<-- [start:handler]
class DebitAccount(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)


class AccountCommandHandler(
    CommandHandler,
    part_of=Account,
    retries=3,
    backoff="exponential",
):
    @handle(DebitAccount)
    def debit(self, command: DebitAccount):
        # A ConnectionError here is retried up to 3 times with
        # exponential backoff before propagating.
        ...


# --8<-- [end:handler]

domain.init()
