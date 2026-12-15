# --8<-- [start:update_email]
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Identifier, String
from protean.utils.globals import current_domain

domain = Domain(name="Users")


class User(Aggregate):
    user_id: Identifier(identifier=True)
    email: String(required=True)


class UpdateEmail(Command, part_of=User):
    user_id: Identifier(identifier=True)
    new_email: String(required=True)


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
