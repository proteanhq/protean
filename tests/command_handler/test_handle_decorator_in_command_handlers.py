import pytest

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import NotSupportedError
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class User(Aggregate):
    email: String()
    name: String()


class Register(Command, part_of=User):
    user_id: Identifier()
    email: String()


class ChangeAddress(Command, part_of=User):
    user_id: Identifier()
    full_address: String()


class UserCommandHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register) -> None:
        pass


class UserCommandHandlersForRegisterAndChangeAddress(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, event: Register) -> None:
        pass

    @handle(ChangeAddress)
    def update_billing_address(self, event: ChangeAddress) -> None:
        pass


class UserCommandHandlersWithTwoRegisterHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, event: Register) -> None:
        pass

    @handle(Register)
    def provision_user_account(self, event: Register) -> None:
        pass


def test_that_a_handler_is_recorded_against_command_handler(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
    test_domain.init(traverse=False)

    assert Register.__type__ in UserCommandHandlers._handlers


def test_that_multiple_handlers_can_be_recorded_against_command_handler(test_domain):
    handlers = UserCommandHandlersForRegisterAndChangeAddress

    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(ChangeAddress)
    test_domain.register(handlers)
    test_domain.init(traverse=False)

    assert set(handlers._handlers) == {
        Register.__type__,
        ChangeAddress.__type__,
    }

    assert len(handlers._handlers[Register.__type__]) == 1
    assert len(handlers._handlers[ChangeAddress.__type__]) == 1
    assert next(iter(handlers._handlers[Register.__type__])) == handlers.register
    assert (
        next(iter(handlers._handlers[ChangeAddress.__type__]))
        == handlers.update_billing_address
    )


def test_that_multiple_handlers_cannot_be_recorded_against_the_same_command(
    test_domain,
):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlersWithTwoRegisterHandlers)

    with pytest.raises(NotSupportedError) as exc:
        test_domain.init(traverse=False)

    assert (
        exc.value.args[0] == "Command Register cannot be handled by multiple handlers"
    )
