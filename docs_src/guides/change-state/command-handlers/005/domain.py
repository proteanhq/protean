from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Float, Identifier, String

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: String(required=True)


class DebitAccount(Command, part_of=Account):
    account_id: Identifier(required=True)
    amount: Float(required=True)


# --8<-- [start:handler]
class AccountCommandHandler(
    CommandHandler,
    part_of=Account,
    retries=2,
    retry_exceptions=[ConnectionError],
):
    @handle(DebitAccount)
    def debit(self, command: DebitAccount):
        # Only a ConnectionError is retried. A TimeoutError propagates at once.
        ...


# --8<-- [end:handler]

domain.init()
