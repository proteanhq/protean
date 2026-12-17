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


def test_part_of_is_mandatory(test_domain):
    class UserCommandHandlers(CommandHandler):
        pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(UserCommandHandlers)

    assert (
        exc.value.args[0]
        == "Command Handler `UserCommandHandlers` needs to be associated with an Aggregate"
    )


def test_part_of_specified_as_a_meta_attribute(test_domain):
    class UserCommandHandlers(CommandHandler, part_of=User):
        pass

    test_domain.register(UserCommandHandlers)
    assert UserCommandHandlers.meta_.part_of == User


def test_part_of_defined_via_annotation(
    test_domain,
):
    class UserCommandHandlers(CommandHandler, part_of=User):
        pass

    test_domain.register(UserCommandHandlers)

    assert UserCommandHandlers.meta_.part_of == User


class TestCommandHandlerStreamCategoryDerivation:
    def test_stream_category_derived_from_aggregate(self, test_domain):
        test_domain.register(User)

        class UserCommandHandler(CommandHandler, part_of=User):
            pass

        test_domain.register(UserCommandHandler)

        assert UserCommandHandler.meta_.stream_category == "test::user:command"

    def test_stream_category_derived_without_explicit_aggregate_registration(
        self, test_domain
    ):
        class UserCommandHandler(CommandHandler, part_of=User):
            pass

        test_domain.register(UserCommandHandler)

        assert (
            UserCommandHandler.meta_.stream_category
            == f"{User.meta_.stream_category}:command"
        )
