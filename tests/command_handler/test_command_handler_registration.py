import pytest

from protean import Aggregate, Command, CommandHandler
from protean.fields import Identifier, String
from protean.utils import _fully_qualified_name


class User(Aggregate):
    email: String()
    name: String()


class Register(Command):
    user_id: Identifier()
    email: String()


def test_registering_an_command_handler_manually(test_domain):
    class UserCommandHandler(CommandHandler, part_of=User):
        pass

    try:
        test_domain.register(UserCommandHandler)
    except Exception:
        pytest.fail("Failed to register an Command Handler manually")

    assert (
        _fully_qualified_name(UserCommandHandler)
        in test_domain.registry.command_handlers
    )


def test_registering_an_command_handler_via_annotation(test_domain):
    try:

        class UserCommandHandler(CommandHandler, part_of=User):
            pass

        test_domain.register(UserCommandHandler)

    except Exception:
        pytest.fail("Failed to register an Command Handler via annotation")

    assert (
        _fully_qualified_name(UserCommandHandler)
        in test_domain.registry.command_handlers
    )
