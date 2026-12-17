import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class User(Aggregate):
    email: String()
    name: String()


class Register(Command, part_of=User):
    id: Identifier()
    email: String()
    name: String()


class Registered(Event):
    id: Identifier()
    email: String()
    name: String()


def test_that_base_command_handler_cannot_be_instantianted():
    with pytest.raises(NotSupportedError):
        CommandHandler()


def test_only_commands_can_be_associated_with_command_handlers(test_domain):
    class UserCommandHandlers(CommandHandler, part_of=User):
        @handle(Registered)
        def something(self, _: Registered):
            pass

    test_domain.register(User)
    test_domain.register(UserCommandHandlers)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "Method `something` in Command Handler `UserCommandHandlers` is not associated with a command"
    )


def test_commands_have_to_be_registered_with_an_aggregate(test_domain):
    # Other tests register ``Register`` with ``User``, which associates the
    # module-level class for the rest of the run, so use a command of its own.
    class Deactivate(Command):
        id: Identifier()

    class UserCommandHandlers(CommandHandler, part_of=User):
        @handle(Deactivate)
        def something(self, _: Deactivate):
            pass

    test_domain.register(User)
    test_domain.register(UserCommandHandlers)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "Command `Deactivate` in Command Handler `UserCommandHandlers` is not associated with an aggregate"
    )


def test_command_and_command_handler_have_to_be_associated_with_same_aggregate(
    test_domain,
):
    class UserCommandHandlers(CommandHandler):
        @handle(Register)
        def something(self, _: Register):
            pass

    class User2(Aggregate):
        email: String()
        name: String()

    test_domain.register(User)
    test_domain.register(User2)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers, part_of=User2)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "Command `Register` in Command Handler `UserCommandHandlers` is not "
        "associated with the same aggregate as the Command Handler"
    )

    test_domain.register(UserCommandHandlers, part_of=User)
