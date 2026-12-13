import warnings
from uuid import uuid4

import pytest

from protean._deprecation import ProteanDeprecationWarning
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import String
from protean.fields.basic import Identifier


class User(BaseAggregate):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(BaseCommand):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


def test_command_definition_without_aggregate_or_stream(test_domain):
    test_domain.register(User, event_sourced=True)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Register)

    assert (
        exc.value.args[0]
        == "Command `Register` needs to be associated with an aggregate or a stream"
    )


def test_that_abstract_commands_can_be_defined_without_aggregate_or_stream(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    try:
        test_domain.register(AbstractCommand, abstract=True)
    except Exception:
        pytest.fail(
            "Abstract commands should be definable without being associated with an aggregate or a stream"
        )


def test_that_abstract_commands_cannot_be_instantiated(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    test_domain.register(AbstractCommand, abstract=True)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_truthy_abstract_flag_also_refuses_command_instantiation(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    test_domain.register(AbstractCommand, abstract=1)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_concrete_subclass_of_abstract_command_can_be_instantiated(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    class ConcreteCommand(AbstractCommand):
        bar: String()

    test_domain.register(User)
    test_domain.register(AbstractCommand, abstract=True)
    test_domain.register(ConcreteCommand, part_of=User)
    test_domain.init(traverse=False)

    command = ConcreteCommand(foo="foo-value", bar="bar-value")

    assert command.foo == "foo-value"
    assert command.bar == "bar-value"


@pytest.mark.eventstore
def test_command_associated_with_aggregate(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        Register(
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
    test_domain.register(User, event_sourced=True, stream_category="foo")
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        Register(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::foo:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::foo:command-{identifier}"


def test_aggregate_cluster_of_event(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    assert Register.meta_.aggregate_cluster == User


class TestRemovedPublishedOption:
    def test_decorator_raises_for_published(self, test_domain):
        with pytest.raises(ConfigurationError, match="Unknown option.*published"):

            @test_domain.command(part_of=User, published=True)
            class Approve(BaseCommand):
                user_id: Identifier(identifier=True)

    def test_register_raises_for_published(self, test_domain):
        class Suspend(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.raises(ConfigurationError, match="Unknown option.*published"):
            test_domain.register(Suspend, part_of=User, published=True)

    def test_direct_command_call_raises_for_published(self, test_domain):
        class Reinstate(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.raises(ConfigurationError, match="Unknown option.*published"):
            test_domain.command(Reinstate, part_of=User, published=True)

    def test_falsy_published_raises(self, test_domain):
        class Archive(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.raises(ConfigurationError, match="Unknown option.*published"):
            test_domain.register(Archive, part_of=User, published=False)

    def test_command_without_published_registers_with_no_warning(self, test_domain):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ProteanDeprecationWarning)

            class Activate(BaseCommand):
                user_id: Identifier(identifier=True)

            test_domain.register(Activate, part_of=User)

        assert getattr(Activate.meta_, "published", None) is None
        assert Activate.meta_.part_of == User

    def test_events_keep_the_published_option(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class OrderPlaced(BaseEvent):
                order_id: Identifier(identifier=True)

            test_domain.register(OrderPlaced, part_of=User, published=True)

        assert not any(isinstance(w.message, ProteanDeprecationWarning) for w in caught)
        assert OrderPlaced.meta_.published is True
