import random
import string
from uuid import uuid4

from protean import Aggregate, Command, CommandHandler, Event
from protean.core.aggregate import apply
from protean.fields import Boolean, Identifier, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Register(Command, part_of="User"):
    user_id = Identifier()
    email = String()


class RenameAndActivate(Command, part_of="User"):
    user_id = Identifier()


class Registered(Event, part_of="User"):
    id = Identifier()
    email = String()


class Renamed(Event, part_of="User"):
    id = Identifier()
    name = String()


class Activated(Event, part_of="User"):
    id = Identifier()


class User(Aggregate, event_sourced=True):
    name = String()
    email = String()
    active = Boolean(default=False)

    @apply
    def registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email

    @apply
    def renamed(self, event: Renamed) -> None:
        self.name = event.name

    @apply
    def activated(self, event: Activated) -> None:
        self.active = True


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register_user(self, command: Register) -> None:
        user = User(id=command.user_id, email=command.email)
        user.raise_(Registered(id=command.user_id, email=command.email))
        current_domain.repository_for(User).add(user)

    @handle(RenameAndActivate)
    def rename_and_activate_user(self, command: RenameAndActivate) -> None:
        user_repo = current_domain.repository_for(User)
        user = user_repo.get(command.user_id)

        user.raise_(
            Renamed(
                id=user.id,
                name="".join(random.choice(string.ascii_uppercase) for i in range(10)),
            )
        )
        user.raise_(Activated(id=user.id))

        user_repo.add(user)


def test_that_multiple_events_are_raised_per_aggregate_in_the_same_uow(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(RenameAndActivate)
    test_domain.register(UserCommandHandler)
    test_domain.register(Registered)
    test_domain.register(Renamed)
    test_domain.register(Activated)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    UserCommandHandler().register_user(
        Register(
            user_id=identifier,
            email="john.doe@example.com",
        )
    )

    UserCommandHandler().rename_and_activate_user(
        RenameAndActivate(
            user_id=identifier,
        )
    )

    messages = test_domain.event_store._adapter.get_category_messages("test::user")

    assert len(messages) == 3
    assert messages[0]["type"] == Registered.__type__
    assert messages[1]["type"] == Renamed.__type__
    assert messages[2]["type"] == Activated.__type__
