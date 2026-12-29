import pytest

from protean import Aggregate, Event
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import auto, field
from protean.utils.reflection import fields


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class UserLoggedInOfUser(Event, part_of=User):
    user_id: str = field(identifier=True)


class UserLoggedIn(Event):
    user_id: str = field(identifier=True)


class AbstractEvent(Event, abstract=True):
    foo: str | None = None


class ConcreteEvent(AbstractEvent, part_of=User):
    bar: str | None = None


class OrderPlaced(Event, part_of=User, published=True):
    order_id: str = field(identifier=True)


class InternalEvent(Event, part_of=User, published=False):
    data: str | None = None


class BadEvent(Event, part_of=User, published="yes"):
    data: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedInOfUser)
    test_domain.init(traverse=False)


def test_event_definition_without_aggregate_or_stream(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(UserLoggedIn)

    assert (
        exc.value.args[0]
        == "Event `UserLoggedIn` needs to be associated with an aggregate or a "
        "stream. Give it `part_of`, or map an event from another system with "
        "`domain.register_external_event()`."
    )


def test_that_abstract_events_can_be_defined_without_aggregate_or_stream(test_domain):
    """An abstract event with no aggregate and no stream registers without raising."""
    test_domain.register(AbstractEvent, abstract=True)

    assert AbstractEvent.meta_.abstract is True
    assert AbstractEvent.meta_.part_of is None


def test_that_abstract_events_cannot_be_instantiated():
    with pytest.raises(NotSupportedError) as exc:
        AbstractEvent(foo="bar")

    assert exc.value.args[0] == (
        "AbstractEvent class has been marked abstract and cannot be instantiated"
    )


def test_that_abstract_events_cannot_be_built_with_model_construct():
    with pytest.raises(NotSupportedError) as exc:
        AbstractEvent.model_construct(foo="bar")

    assert exc.value.args[0] == (
        "AbstractEvent class has been marked abstract and cannot be instantiated"
    )


def test_that_truthy_abstract_flag_also_refuses_instantiation(test_domain):
    class AbstractEvent(Event):
        foo: str | None = None

    test_domain.register(AbstractEvent, abstract=1)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractEvent(foo="bar")

    assert exc.value.args[0] == (
        "AbstractEvent class has been marked abstract and cannot be instantiated"
    )


def test_that_a_non_bool_abstract_flag_is_rejected_at_class_creation():
    """The `abstract` class keyword takes only `True` or `False`."""
    with pytest.raises(ConfigurationError) as exc:

        class AbstractEvent(Event, abstract=1):
            foo: str | None = None

    assert exc.value.args[0] == (
        "`abstract` on `AbstractEvent` takes `True` or `False`, got 1."
    )


def test_that_concrete_subclass_of_abstract_event_can_be_instantiated(test_domain):
    test_domain.register(ConcreteEvent)
    test_domain.init(traverse=False)

    event = ConcreteEvent(foo="foo-value", bar="bar-value")

    assert event.foo == "foo-value"
    assert event.bar == "bar-value"
    assert "foo" in fields(ConcreteEvent)


def test_that_part_of_is_resolved_correctly():
    assert UserLoggedInOfUser.meta_.part_of == User


def test_aggregate_cluster_of_event():
    assert UserLoggedInOfUser.meta_.aggregate_cluster == User


class TestPublishedOption:
    def test_published_defaults_to_false(self):
        assert UserLoggedInOfUser.meta_.published is False

    def test_published_true_is_accepted(self, test_domain):
        test_domain.register(OrderPlaced)

        assert OrderPlaced.meta_.published is True

    def test_published_false_is_accepted(self, test_domain):
        test_domain.register(InternalEvent)

        assert InternalEvent.meta_.published is False

    def test_invalid_published_raises_error(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(BadEvent)

        assert "invalid `published` option" in exc.value.args[0]
