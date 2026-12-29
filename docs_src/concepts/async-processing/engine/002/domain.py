from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Identity")


# --8<-- [start:user]
class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: str
    active: bool = True


class RegisterUser(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str


class DeactivateUser(Command, part_of=User):
    user_id: str = field(identifier=True)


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
