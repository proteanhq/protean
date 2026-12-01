import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import Identifier, String, Text
from protean.utils.mixins import handle


class UnknownCommand(BaseCommand):
    foo: String()


class User(BaseAggregate):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(BaseCommand):
    user_id: Identifier()
    email: String()


class ChangeAddress(BaseCommand):
    user_id: Identifier()
    full_address: String()


class UserCommandHandlers(BaseCommandHandler):
    @handle(Register)
    def register(self, _: Register) -> None:
        pass


class AdminUserCommandHandlers(BaseCommandHandler):
    @handle(Register)
    def register(self, _: Register) -> None:
        pass


class Post(BaseAggregate):
    topic: String()
    content: Text()


class Create(BaseCommand):
    id: Identifier()
    topic: String()
    content: Text()


class PostCommandHandler(BaseCommandHandler):
    @handle(Create)
    def create_new_post(self, _: Create):
        pass


def test_retrieving_handler_by_command(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(ChangeAddress, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
    test_domain.register(Post, event_sourced=True)
    test_domain.register(Create, part_of=Post)
    test_domain.register(PostCommandHandler, part_of=Post)
    test_domain.init(traverse=False)

    assert test_domain.command_handler_for(Register()) == UserCommandHandlers
    assert test_domain.command_handler_for(Create()) == PostCommandHandler


def test_for_no_errors_when_no_handler_method_has_not_been_defined_for_a_command(
    test_domain,
):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(ChangeAddress, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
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
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
    test_domain.register(AdminUserCommandHandlers, part_of=User)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert (
        exc.value.args[0]
        == f"Commands cannot be handled by multiple handlers: {Register.__type__}"
    )


def test_duplicate_command_handlers_reported_by_check(test_domain):
    """The collision is also surfaced by `domain.check()` / `protean check`,
    via `validate_all()`, rather than only the fail-fast `init()` path."""
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
    test_domain.register(AdminUserCommandHandlers, part_of=User)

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

    class AddressCommandHandlers(BaseCommandHandler):
        @handle(ChangeAddress)
        def change_address(self, _: ChangeAddress) -> None:
            pass

    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(ChangeAddress, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
    test_domain.register(AddressCommandHandlers, part_of=User)
    test_domain.init(traverse=False)

    # TODO(#2453): expect IncorrectUsageError once _handle raises it here.
    with pytest.raises(StopIteration):
        AddressCommandHandlers._handle(Register(user_id="1", email="a@b.com"))

    assert set(AddressCommandHandlers._handlers) == {ChangeAddress.__type__}
    assert (
        test_domain.command_handler_for(Register(user_id="1", email="a@b.com"))
        is UserCommandHandlers
    )
    assert test_domain.check(traverse=False)["errors"] == []
