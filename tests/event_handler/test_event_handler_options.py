import pytest

from protean import Aggregate, Event, EventHandler
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import Identifier, String


class User(Aggregate):
    email: String()
    name: String()


class Registered(Event):
    user_id: Identifier()
    email: String()


class UserEventHandlers(EventHandler, part_of=User):
    pass


class UserEventHandlersWithStreamCategory(EventHandler, stream_category="test::user"):
    pass


class UserEventHandlersWithPartOfAndStreamCategory(
    EventHandler, part_of=User, stream_category="test::person"
):
    pass


class UserEventHandlersWithSourceStream(
    EventHandler, part_of=User, source_stream="email"
):
    pass


class UserEventHandlersWithoutPartOf(EventHandler):
    pass


def test_that_base_command_handler_cannot_be_instantianted():
    with pytest.raises(NotSupportedError):
        EventHandler()


def test_part_of_specified_during_registration(test_domain):
    test_domain.register(UserEventHandlers)
    assert UserEventHandlers.meta_.part_of == User


def test_part_of_specified_as_a_meta_attribute(test_domain):
    test_domain.register(UserEventHandlers)
    assert UserEventHandlers.meta_.part_of == User


def test_part_of_defined_via_annotation(
    test_domain,
):
    test_domain.register(UserEventHandlers)

    assert UserEventHandlers.meta_.part_of == User


def test_stream_category_option(test_domain):
    test_domain.register(UserEventHandlersWithStreamCategory)
    assert UserEventHandlersWithStreamCategory.meta_.stream_category == "test::user"


def test_options_defined_at_different_levels(test_domain):
    test_domain.register(UserEventHandlersWithPartOfAndStreamCategory)
    assert UserEventHandlersWithPartOfAndStreamCategory.meta_.part_of == User
    assert (
        UserEventHandlersWithPartOfAndStreamCategory.meta_.stream_category
        == "test::person"
    )


def test_that_a_default_stream_category_is_derived_from_part_of(test_domain):
    test_domain.register(User)
    test_domain.register(UserEventHandlers)
    assert UserEventHandlers.meta_.stream_category == "test::user"


def test_source_stream_option(test_domain):
    test_domain.register(UserEventHandlersWithSourceStream)
    assert UserEventHandlersWithSourceStream.meta_.source_stream == "test::email"


def test_that_aggregate_or_stream_category_has_to_be_specified(test_domain):
    with pytest.raises(IncorrectUsageError):
        test_domain.register(UserEventHandlersWithoutPartOf)
