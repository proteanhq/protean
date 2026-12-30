from protean import Aggregate, Command, CommandHandler, Domain, handle

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: str


# --8<-- [start:handler]
class DebitAccount(Command, part_of=Account):
    account_id: str
    amount: float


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
