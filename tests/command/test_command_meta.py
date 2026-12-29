import warnings
from uuid import uuid4

import pytest

from protean import Aggregate, Command, Event
from protean._deprecation import ProteanDeprecationWarning
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import auto, field


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class UserWithCustomStream(Aggregate, event_sourced=True, stream_category="foo"):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class RegisterPartOfUser(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class RegisterPartOfUserWithCustomStream(Command, part_of=UserWithCustomStream):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class AbstractCommand(Command, abstract=True):
    foo: str | None = None


class ConcreteCommand(AbstractCommand, part_of=User):
    bar: str | None = None


class Suspend(Command):
    user_id: str = field(identifier=True)


class Reinstate(Command):
    user_id: str = field(identifier=True)


def test_command_definition_without_aggregate_or_stream(test_domain):
    test_domain.register(User)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Register)

    assert (
        exc.value.args[0]
        == "Command `Register` needs to be associated with an aggregate or a stream"
    )


def test_that_abstract_commands_can_be_defined_without_aggregate_or_stream(
    test_domain,
):
    """An abstract command with no aggregate and no stream registers without raising."""
    test_domain.register(AbstractCommand, abstract=True)

    assert AbstractCommand.meta_.abstract is True
    assert AbstractCommand.meta_.part_of is None
    assert getattr(AbstractCommand.meta_, "stream_category", None) is None


def test_that_abstract_commands_cannot_be_instantiated(test_domain):
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_truthy_abstract_flag_also_refuses_command_instantiation(test_domain):
    class AbstractCommand(Command):
        foo: str | None = None

    test_domain.register(AbstractCommand, abstract=1)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_a_non_bool_abstract_flag_is_rejected_at_class_creation():
    """The `abstract` class keyword takes only `True` or `False`."""
    with pytest.raises(ConfigurationError) as exc:

        class AbstractCommand(Command, abstract=1):
            foo: str | None = None

    assert exc.value.args[0] == (
        "`abstract` on `AbstractCommand` takes `True` or `False`, got 1."
    )


def test_that_concrete_subclass_of_abstract_command_can_be_instantiated(test_domain):
    test_domain.register(User)
    test_domain.register(ConcreteCommand)
    test_domain.init(traverse=False)

    command = ConcreteCommand(foo="foo-value", bar="bar-value")

    assert command.foo == "foo-value"
    assert command.bar == "bar-value"


@pytest.mark.eventstore
def test_command_associated_with_aggregate(test_domain):
    test_domain.register(User)
    test_domain.register(RegisterPartOfUser)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        RegisterPartOfUser(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::user:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::user:command-{identifier}"


@pytest.mark.eventstore
def test_command_associated_with_aggregate_with_custom_stream_name(test_domain):
    test_domain.register(UserWithCustomStream)
    test_domain.register(RegisterPartOfUserWithCustomStream)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        RegisterPartOfUserWithCustomStream(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::foo:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::foo:command-{identifier}"


def test_aggregate_cluster_of_event(test_domain):
    test_domain.register(User)
    test_domain.register(RegisterPartOfUser)
    test_domain.init(traverse=False)

    assert RegisterPartOfUser.meta_.aggregate_cluster == User


def test_class_statement_sets_version_without_registration():
    class Placed(Command, version=2):
        order_id: str = field(identifier=True)

    assert Placed.__version__ == 2


@pytest.mark.parametrize("bad", [0, -1, "2", 1.0, True])
def test_class_statement_rejects_invalid_version_without_registration(bad):
    with pytest.raises(IncorrectUsageError, match="must be a positive integer"):

        class Placed(Command, version=bad):
            order_id: str = field(identifier=True)


def test_abstract_class_statement_leaves_version_unapplied(test_domain):
    class PlaceBase(Command, abstract=True, version=2):
        order_id: str = field(identifier=True)

    class Place(PlaceBase, domain=test_domain, part_of=User):
        pass

    test_domain.init(traverse=False)

    assert PlaceBase.__version__ == 1
    assert Place.__type__ == "Test.Place.v1"


def test_abstract_class_statement_accepts_invalid_version():
    class PlaceBase(Command, abstract=True, version=0):
        order_id: str = field(identifier=True)

    assert PlaceBase.__version__ == 1


class TestRemovedPublishedOption:
    def test_class_keyword_raises_for_published(self):
        """The `published` class keyword on a command raises at class creation."""
        with pytest.raises(
            ConfigurationError, match="Unknown class keyword.*published"
        ):

            class Approve(Command, part_of=User, published=True):
                user_id: str = field(identifier=True)

    def test_register_raises_for_published(self, test_domain):
        with pytest.raises(ConfigurationError, match="Unknown option.*published"):
            test_domain.register(Suspend, part_of=User, published=True)

    def test_direct_command_call_raises_for_published(self, test_domain):
        with pytest.raises(ConfigurationError, match="Unknown option.*published"):
            test_domain.command(Reinstate, part_of=User, published=True)

    def test_falsy_published_raises(self):
        """A falsy `published` class keyword on a command also raises."""
        with pytest.raises(
            ConfigurationError, match="Unknown class keyword.*published"
        ):

            class Archive(Command, part_of=User, published=False):
                user_id: str = field(identifier=True)

    def test_command_without_published_registers_with_no_warning(self, test_domain):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ProteanDeprecationWarning)

            class Activate(Command, part_of=User):
                user_id: str = field(identifier=True)

            test_domain.register(Activate)

        assert getattr(Activate.meta_, "published", None) is None
        assert Activate.meta_.part_of == User

    def test_events_keep_the_published_option(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class OrderPlaced(Event, part_of=User, published=True):
                order_id: str = field(identifier=True)

            test_domain.register(OrderPlaced)

        assert not any(isinstance(w.message, ProteanDeprecationWarning) for w in caught)
        assert OrderPlaced.meta_.published is True
