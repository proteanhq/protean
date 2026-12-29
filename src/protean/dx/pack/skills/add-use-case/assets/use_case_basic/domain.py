"""Register an Account through a command, its handler and an event."""

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import field

domain = Domain()


class AccountRegistered(Event, part_of="Account"):
    """A user registered a new account."""

    account_id: str
    username: str = field(max_length=50)
    email: str = field(max_length=200)


class Account(Aggregate):
    """A user account."""

    username: str = field(max_length=50)
    email: str = field(max_length=200)
    status: str = field(max_length=20, default="active")

    @classmethod
    def register(cls, username, email):
        account = cls(username=username, email=email)
        account.raise_(
            AccountRegistered(
                account_id=account.id,
                username=account.username,
                email=account.email,
            )
        )
        return account


class RegisterAccount(Command, part_of="Account"):
    """A request to register a new account."""

    username: str = field(max_length=50)
    email: str = field(max_length=200)


class AccountCommandHandler(CommandHandler, part_of=Account):
    """Handles the commands that change an Account."""

    @handle(RegisterAccount)
    def handle_register(self, command: RegisterAccount):
        account = Account.register(
            username=command.username,
            email=command.email,
        )
        domain.repository_for(Account).add(account)


domain.init()
