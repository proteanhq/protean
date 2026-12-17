"""The ``version=`` option and the ``__version__`` attribute both set an event's version."""

import pytest

from protean import Aggregate, Event, Upcaster
from protean.exceptions import IncorrectUsageError
from protean.fields import String
from protean.fields.basic import Identifier
from protean.utils.eventing import Message


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order, version=2):
    order_id = Identifier(identifier=True)
    currency = String(default="USD")


class OrderPlacedWithVersion3(Event, part_of=Order, version=3):
    order_id = Identifier(identifier=True)


# The type string reads the class name, so this class keeps the name
# `OrderPlaced`.
OrderPlacedWithVersion4 = type(
    "OrderPlaced",
    (Event,),
    {"order_id": Identifier(identifier=True)},
    part_of=Order,
    version=4,
)


class OrderPlacedWithVersionAttribute(Event, part_of=Order):
    __version__ = 5
    order_id = Identifier(identifier=True)


class OrderPlacedWithDefaultVersion(Event, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderPlacedWithVersion6(Event, part_of=Order, version=6):
    order_id = Identifier(identifier=True)


class OrderPlacedWithVersionTwice(Event, part_of=Order, version=2):
    __version__ = 2
    order_id = Identifier(identifier=True)


class OrderPlacedWithoutKeywords(Event):
    __version__ = 2
    order_id = Identifier(identifier=True)


class OrderPlacedWithBooleanVersion(Event, part_of=Order, version=True):
    order_id = Identifier(identifier=True)


class OrderPlacedWithZeroVersion(Event, part_of=Order, version=0):
    order_id = Identifier(identifier=True)


class OrderPlacedWithNegativeVersion(Event, part_of=Order, version=-1):
    order_id = Identifier(identifier=True)


class OrderPlacedWithStringVersion(Event, part_of=Order, version="3"):
    order_id = Identifier(identifier=True)


class OrderPlacedWithFloatVersion(Event, part_of=Order, version=1.0):
    order_id = Identifier(identifier=True)


class UpcastOrderPlaced(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data.setdefault("currency", "EUR")
        return data


class TestVersionOption:
    def test_version_option_sets_version(self, test_domain):
        test_domain.register(OrderPlacedWithVersion3)

        assert OrderPlacedWithVersion3.__version__ == 3

    def test_version_option_sets_another_version(self, test_domain):
        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 2

    def test_version_option_on_plain_class(self, test_domain):
        """The decorator builds a new `Event` class from a plain class and sets its version."""

        @test_domain.event(part_of=Order, version=3)
        class OrderPlaced:
            order_id = Identifier(identifier=True)

        assert OrderPlaced.__version__ == 3

    def test_version_option_feeds_type_string(self, test_domain):
        test_domain.register(OrderPlacedWithVersion4)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert OrderPlacedWithVersion4.__type__ == "Test.OrderPlaced.v4"

    def test_class_attribute_still_works(self, test_domain):
        test_domain.register(OrderPlacedWithVersionAttribute)

        assert OrderPlacedWithVersionAttribute.__version__ == 5

    def test_default_version_is_one(self, test_domain):
        test_domain.register(OrderPlacedWithDefaultVersion)

        assert OrderPlacedWithDefaultVersion.__version__ == 1

    def test_version_option_reflected_in_instance_metadata(self, test_domain):
        test_domain.register(OrderPlacedWithVersion6)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        event = OrderPlacedWithVersion6(order_id="o1")
        assert event._metadata.domain.version == 6


class TestVersionOptionRejected:
    def test_both_forms_raise(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="declares its version twice"):
            test_domain.register(OrderPlacedWithVersionTwice)

    def test_both_forms_raise_via_register(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="declares its version twice"):
            test_domain.register(OrderPlacedWithoutKeywords, part_of=Order, version=2)

    @pytest.mark.parametrize(
        "event_cls",
        [
            OrderPlacedWithZeroVersion,
            OrderPlacedWithNegativeVersion,
            OrderPlacedWithStringVersion,
            OrderPlacedWithFloatVersion,
        ],
    )
    def test_invalid_version_option_raises(self, test_domain, event_cls):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(event_cls)

    def test_boolean_version_option_rejected(self, test_domain):
        """`bool` is a subclass of `int` but is never a valid version."""
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(OrderPlacedWithBooleanVersion)

    @pytest.mark.parametrize("bad", [0, -1, True])
    def test_invalid_class_attribute_still_rejected(self, test_domain, bad):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):

            class OrderPlaced(Event, part_of=Order):
                __version__ = bad
                order_id = Identifier(identifier=True)


class TestVersionOptionWithUpcaster:
    def test_upcaster_chain_off_version_option_event(self, test_domain):
        """The upcaster's `to_version` matches the `vN` in the type string."""
        test_domain.register(OrderPlaced)

        test_domain.register(Order)
        test_domain.register(UpcastOrderPlaced)
        test_domain.init(traverse=False)

        assert OrderPlaced.__type__ == "Test.OrderPlaced.v2"

        # A v1 payload lacks `currency`; the upcaster fills it.
        raw = {
            "data": {"order_id": "o1"},
            "metadata": {
                "headers": {
                    "id": "m1",
                    "type": "Test.OrderPlaced.v1",
                    "time": "2025-01-01T00:00:00+00:00",
                    "stream": "test::order-1",
                },
                "envelope": {"specversion": "1.0"},
                "domain": {
                    "fqn": "app.OrderPlaced",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "stream_category": "test::order",
                    "version": 1,
                    "sequence_id": "0",
                    "asynchronous": True,
                },
            },
        }
        with test_domain.domain_context():
            event = Message.deserialize(raw, validate=False).to_domain_object()

        assert isinstance(event, OrderPlaced)
        # The field default is "USD", so "EUR" proves the upcaster ran.
        assert event.currency == "EUR"
