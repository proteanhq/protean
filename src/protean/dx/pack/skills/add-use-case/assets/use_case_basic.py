"""Register an Account through a command, its handler and an event."""

from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain(__name__)


@domain.event(part_of="Account")
class AccountRegistered:
    """A user registered a new account."""

    account_id: Identifier(required=True)
    username: String(required=True)
    email: String(required=True)


@domain.aggregate
class Account:
    """A user account."""

    username: String(required=True, max_length=50)
    email: String(required=True, max_length=200)
    status: String(default="active")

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


@domain.command(part_of="Account")
class RegisterAccount:
    """A request to register a new account."""

    username: String(required=True, max_length=50)
    email: String(required=True, max_length=200)


@domain.command_handler(part_of=Account)
class AccountCommandHandler:
    """Handles the commands that change an Account."""

    @handle(RegisterAccount)
    def handle_register(self, command: RegisterAccount):
        account = Account.register(
            username=command.username,
            email=command.email,
        )
        domain.repository_for(Account).add(account)
