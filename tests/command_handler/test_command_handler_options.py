import pytest

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String


class User(Aggregate):
    email: String()
    name: String()


class Register(Command):
    user_id: Identifier()
    email: String()


class UserCommandHandlers(CommandHandler):
    pass


class UserCommandHandlersWithPartOf(CommandHandler, part_of=User):
    pass


class UserCommandHandler(CommandHandler, part_of=User):
    pass


def test_part_of_is_mandatory(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(UserCommandHandlers)

    assert (
        exc.value.args[0]
        == "Command Handler `UserCommandHandlers` needs to be associated with an Aggregate"
    )


def test_part_of_specified_as_a_class_keyword(test_domain):
    test_domain.register(UserCommandHandlersWithPartOf)
    assert UserCommandHandlersWithPartOf.meta_.part_of == User


def test_part_of_kept_on_registration(
    test_domain,
):
    """A `part_of` class keyword stays on the handler after `register()`."""
    test_domain.register(UserCommandHandlersWithPartOf)

    assert UserCommandHandlersWithPartOf.meta_.part_of == User


class TestCommandHandlerStreamCategoryDerivation:
    def test_stream_category_derived_from_aggregate(self, test_domain):
        test_domain.register(User)
        test_domain.register(UserCommandHandler)

        assert UserCommandHandler.meta_.stream_category == "test::user:command"

    def test_stream_category_derived_without_explicit_aggregate_registration(
        self, test_domain
    ):
        test_domain.register(UserCommandHandler)

        assert (
            UserCommandHandler.meta_.stream_category
            == f"{User.meta_.stream_category}:command"
        )
