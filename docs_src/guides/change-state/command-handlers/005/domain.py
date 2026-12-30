from protean import Aggregate, Command, CommandHandler, Domain, handle

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: str


class DebitAccount(Command, part_of=Account):
    account_id: str
    amount: float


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
