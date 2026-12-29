import re

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import auto
from protean.utils.mixins import handle


class UnknownCommand(Command):
    foo: str | None = None


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    user_id: str | None = None
    email: str | None = None


class ChangeAddress(Command, part_of=User):
    user_id: str | None = None
    full_address: str | None = None


class UserCommandHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, _: Register) -> None:
        pass


class AdminUserCommandHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, _: Register) -> None:
        pass


class Post(Aggregate, event_sourced=True):
    topic: str | None = None
    content: str | None = None


class Create(Command, part_of=Post):
    id: str | None = None
    topic: str | None = None
    content: str | None = None


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(Create)
    def create_new_post(self, _: Create):
        pass


class AddressCommandHandlers(CommandHandler, part_of=User):
    @handle(ChangeAddress)
    def change_address(self, _: ChangeAddress) -> None:
        pass


def test_retrieving_handler_by_command(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(ChangeAddress)
    test_domain.register(UserCommandHandlers)
    test_domain.register(Post)
    test_domain.register(Create)
    test_domain.register(PostCommandHandler)
    test_domain.init(traverse=False)

    assert test_domain.command_handler_for(Register()) == UserCommandHandlers
    assert test_domain.command_handler_for(Create()) == PostCommandHandler


def test_for_no_errors_when_no_handler_method_has_not_been_defined_for_a_command(
    test_domain,
):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(ChangeAddress)
    test_domain.register(UserCommandHandlers)
    test_domain.init(traverse=False)

    assert test_domain.command_handler_for(ChangeAddress()) is None


def test_retrieving_handlers_for_unknown_command(test_domain):
    with pytest.raises(ConfigurationError) as exc:
        test_domain.command_handler_for(UnknownCommand)

    assert (
        exc.value.args[0]
        == "Command `UnknownCommand` needs to be associated with an aggregate"
    )


def test_error_on_defining_multiple_handlers_for_a_command(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
    test_domain.register(AdminUserCommandHandlers)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert (
        exc.value.args[0]
        == f"Commands cannot be handled by multiple handlers: {Register.__type__}"
    )


def test_duplicate_command_handlers_reported_by_check(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
    test_domain.register(AdminUserCommandHandlers)

    report = test_domain.check(traverse=False)

    assert report["status"] == "fail"
    collisions = [
        e
        for e in report["errors"]
        if e["element"] == "_validate_unique_command_handlers"
    ]
    assert len(collisions) == 1
    assert Register.__type__ in collisions[0]["message"]


def test_dispatching_an_unhandled_command_leaves_the_handler_map_unchanged(
    test_domain,
):
    """Dispatching an unhandled command adds no key to the handler map (#2448)."""
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(ChangeAddress)
    test_domain.register(UserCommandHandlers)
    test_domain.register(AddressCommandHandlers)
    test_domain.init(traverse=False)

    with pytest.raises(
        IncorrectUsageError,
        match=f"^{re.escape('`AddressCommandHandlers` has no handler method for `Register`')}$",
    ):
        AddressCommandHandlers._handle(Register(user_id="1", email="a@b.com"))

    assert set(AddressCommandHandlers._handlers) == {ChangeAddress.__type__}
    assert (
        test_domain.command_handler_for(Register(user_id="1", email="a@b.com"))
        is UserCommandHandlers
    )
    assert test_domain.check(traverse=False)["errors"] == []
