import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils.mixins import handle


class User(Aggregate):
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class Registered(Event):
    id: str | None = None
    email: str | None = None
    name: str | None = None


def test_that_base_command_handler_cannot_be_instantianted():
    with pytest.raises(NotSupportedError):
        CommandHandler()


class UserCommandHandlers(CommandHandler, part_of=User):
    @handle(Registered)
    def something(self, _: Registered):
        pass


class Deactivate(Command):
    id: str | None = None


class OtherUser(Aggregate):
    email: str | None = None
    name: str | None = None


def test_only_commands_can_be_associated_with_command_handlers(test_domain):
    test_domain.register(User)
    test_domain.register(UserCommandHandlers)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "Method `something` in Command Handler `UserCommandHandlers` is not associated with a command"
    )


class TestCommandWithoutAggregate:
    class UserCommandHandlers(CommandHandler, part_of=User):
        @handle(Deactivate)
        def something(self, _: Deactivate):
            pass

    def test_commands_have_to_be_registered_with_an_aggregate(self, test_domain):
        test_domain.register(User)
        test_domain.register(self.UserCommandHandlers)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == (
            "Command `Deactivate` in Command Handler `UserCommandHandlers` is not associated with an aggregate"
        )


class TestCommandOfAnotherAggregate:
    class UserCommandHandlers(CommandHandler, part_of=OtherUser):
        @handle(Register)
        def something(self, _: Register):
            pass

    def test_command_and_command_handler_have_to_be_associated_with_same_aggregate(
        self,
        test_domain,
    ):
        test_domain.register(User)
        test_domain.register(OtherUser)
        test_domain.register(Register)
        test_domain.register(self.UserCommandHandlers)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == (
            "Command `Register` in Command Handler `UserCommandHandlers` is not "
            "associated with the same aggregate as the Command Handler"
        )
