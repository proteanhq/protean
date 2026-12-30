# --8<-- [start:update_email]
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Users")


type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str


class UpdateEmail(Command, part_of=User):
    user_id: UserId = field(identifier=True)
    new_email: str


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(UpdateEmail)
    def update_email(self, command: UpdateEmail) -> None:
        repo = current_domain.repository_for(User)
        user = repo.get(command.user_id)
        user.email = command.new_email
        repo.add(user)
        # Naturally idempotent: setting email to the same value
        # produces the same aggregate state.


# --8<-- [end:update_email]

domain.init()
