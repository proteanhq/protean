import pytest

from protean import Aggregate, Command, CommandHandler
from protean.utils import _fully_qualified_name


class User(Aggregate):
    email: str | None = None
    name: str | None = None


class Register(Command):
    user_id: str | None = None
    email: str | None = None


class UserCommandHandler(CommandHandler, part_of=User):
    pass


def test_registering_an_command_handler_manually(test_domain):
    try:
        test_domain.register(UserCommandHandler)
    except Exception:
        pytest.fail("Failed to register an Command Handler manually")

    assert (
        _fully_qualified_name(UserCommandHandler)
        in test_domain.registry.command_handlers
    )


def test_registering_an_command_handler_with_class_keywords(test_domain):
    """A handler that declares `part_of` as a class keyword registers without options."""
    try:
        test_domain.register(UserCommandHandler)
    except Exception:
        pytest.fail(
            "Failed to register an Command Handler declared with class keywords"
        )

    assert (
        _fully_qualified_name(UserCommandHandler)
        in test_domain.registry.command_handlers
    )
