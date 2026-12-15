from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import Boolean, Identifier, String

domain = Domain(name="Identity")


# --8<-- [start:user]
class User(Aggregate):
    user_id: Identifier(identifier=True)
    email: String(required=True)
    active: Boolean(default=True)


class RegisterUser(Command, part_of=User):
    user_id: Identifier(identifier=True)
    email: String(required=True)


class DeactivateUser(Command, part_of=User):
    user_id: Identifier(identifier=True)


# --8<-- [end:user]


# --8<-- [start:handlers]
# Two command handlers for the same aggregate
class RegisterUserHandler(CommandHandler, part_of=User):
    @handle(RegisterUser)
    def register(self, command):
        user = User(user_id=command.user_id, email=command.email)
        current_domain.repository_for(User).add(user)


class DeactivateUserHandler(CommandHandler, part_of=User):
    @handle(DeactivateUser)
    def deactivate(self, command):
        repo = current_domain.repository_for(User)
        user = repo.get(command.user_id)
        user.active = False
        repo.add(user)


# The engine creates ONE subscription keyed as "commands:{stream_category}"
# that routes RegisterUser → RegisterUserHandler
# and DeactivateUser → DeactivateUserHandler
# --8<-- [end:handlers]

domain.init()
