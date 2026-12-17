from unittest import mock

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class User(Aggregate):
    email: String()
    name: String()


class Register(Command, part_of=User):
    user_id: Identifier()
    email: String()


def dummy(*args):
    pass


class UserCommandHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register) -> None:
        dummy(self, command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
    test_domain.init(traverse=False)


# The patch target imports `dummy` by its dotted module path, which needs the
# `__init__.py` file in tests/command_handler.
@mock.patch("protean.utils.mixins.UnitOfWork.__enter__")
@mock.patch("tests.command_handler.test_uow_around_command_handlers.dummy")
@mock.patch("protean.utils.mixins.UnitOfWork.__exit__")
def test_that_method_is_enclosed_in_uow(mock_exit, mock_dummy, mock_enter):
    mock_parent = mock.Mock()

    mock_parent.attach_mock(mock_enter, "m1")
    mock_parent.attach_mock(mock_dummy, "m2")
    mock_parent.attach_mock(mock_exit, "m3")

    handler_obj = UserCommandHandlers()
    command = Register(user_id=1, email="foo@bar.com")

    handler_obj.register(command)

    mock_parent.assert_has_calls(
        [
            mock.call.m1(),
            mock.call.m2(handler_obj, command),
            mock.call.m3(None, None, None),
        ]
    )
