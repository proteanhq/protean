import pytest

from protean import Aggregate, Domain, Event, ValueObject
from protean.exceptions import (
    ConfigurationError,
    ValidationError,
)
from protean.fields import field

pytestmark = pytest.mark.no_test_domain


def test_is_event_sourced_raises_after_its_removal_in_0_19():
    domain = Domain(name="Banking")

    with pytest.raises(ConfigurationError, match="did you mean 'event_sourced'"):

        class Account(Aggregate, is_event_sourced=True):
            pass

        domain.register(Account)


def test_passing_is_fact_event_raises_configuration_error():
    domain = Domain(name="Ordering")

    class Order(Aggregate):
        customer: str | None = None

    domain.register(Order)

    with pytest.raises(
        ConfigurationError,
        match="`is_fact_event` on `OrderPlaced` are set by the framework",
    ):

        class OrderPlaced(Event, part_of=Order, is_fact_event=True):
            customer: str | None = None

        domain.register(OrderPlaced)


def test_a_sanitizing_string_checks_the_length_after_escaping():
    domain = Domain(name="Notes")

    class Note(ValueObject):
        body: str | None = field(max_length=10, sanitize=True, default=None)

    domain.register(Note)

    with pytest.raises(ValidationError) as exc_info:
        Note(body="a & b & c")

    assert exc_info.value.messages == {
        "body": [
            "String has 17 characters after sanitization, exceeding max_length of 10"
        ]
    }
