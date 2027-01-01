# --8<-- [start:import]
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Accounts")
# --8<-- [end:import]


# --8<-- [start:handler]
type AccountId = str


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    email: str
    name: str


class RegisterCommand(Command, part_of=Account):
    email: str
    name: str


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(RegisterCommand)
    def register(self, command: RegisterCommand) -> AccountId:
        account = Account(email=command.email, name=command.name)
        current_domain.repository_for(Account).add(account)

        # Return the account ID for immediate use
        return account.account_id


# --8<-- [end:handler]


# --8<-- [start:process_sync]
def register_account(command):
    # Process command synchronously and get the return value
    result = domain.process(command, asynchronous=False)
    return result


# --8<-- [end:process_sync]


# --8<-- [start:process_async]
def submit_registration(command):
    # Process command asynchronously (default)
    position = domain.process(command)  # or domain.process(command, asynchronous=True)
    return position


# --8<-- [end:process_async]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        account_id = register_account(
            RegisterCommand(email="jane@example.com", name="Jane Doe")
        )
        account = domain.repository_for(Account).get(account_id)
        print(account.email, account.name)
