"""The ``version=`` option and the ``__version__`` attribute both set an event's version."""

import pytest

from protean import Aggregate, Event, Upcaster
from protean.exceptions import IncorrectUsageError
from protean.fields import String
from protean.fields.basic import Identifier
from protean.utils.eventing import Message


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class TestVersionOption:
    def test_version_option_sets_version(self, test_domain):
        class OrderPlaced(Event, part_of=Order, version=3):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 3

    def test_version_option_via_register(self, test_domain):
        class OrderPlaced(Event, part_of=Order, version=2):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 2

    def test_version_option_on_plain_class(self, test_domain):
        """A plain class makes `_derive_element_class` build a new class.

        Every other test here passes a `BaseEvent` subclass, which
        `_derive_element_class` changes in place.
        """

        class OrderPlaced(Event, part_of=Order, version=3):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 3

    def test_version_option_feeds_type_string(self, test_domain):
        class OrderPlaced(Event, part_of=Order, version=4):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert OrderPlaced.__type__ == "Test.OrderPlaced.v4"

    def test_class_attribute_still_works(self, test_domain):
        class OrderPlaced(Event, part_of=Order):
            __version__ = 5
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 5

    def test_default_version_is_one(self, test_domain):
        class OrderPlaced(Event, part_of=Order):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        assert OrderPlaced.__version__ == 1

    def test_version_option_reflected_in_instance_metadata(self, test_domain):
        class OrderPlaced(Event, part_of=Order, version=6):
            order_id = Identifier(identifier=True)

        test_domain.register(OrderPlaced)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        event = OrderPlaced(order_id="o1")
        assert event._metadata.domain.version == 6


class TestVersionOptionRejected:
    def test_both_forms_raise(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="declares its version twice"):

            class OrderPlaced(Event, part_of=Order, version=2):
                __version__ = 2
                order_id = Identifier(identifier=True)

            test_domain.register(OrderPlaced)

    def test_both_forms_raise_via_register(self, test_domain):
        class OrderPlaced(Event, part_of=Order, version=2):
            __version__ = 2
            order_id = Identifier(identifier=True)

        with pytest.raises(IncorrectUsageError, match="declares its version twice"):
            test_domain.register(OrderPlaced)

    @pytest.mark.parametrize("bad", [0, -1, "3", 1.0])
    def test_invalid_version_option_raises(self, test_domain, bad):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):

            class OrderPlaced(Event, part_of=Order, version=bad):
                order_id = Identifier(identifier=True)

            test_domain.register(OrderPlaced)

    def test_boolean_version_option_rejected(self, test_domain):
        """`bool` is a subclass of `int` but is never a valid version."""
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):

            class OrderPlaced(Event, part_of=Order, version=True):
                order_id = Identifier(identifier=True)

            test_domain.register(OrderPlaced)

    @pytest.mark.parametrize("bad", [0, -1, True])
    def test_invalid_class_attribute_still_rejected(self, test_domain, bad):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):

            class OrderPlaced(Event, part_of=Order):
                __version__ = bad
                order_id = Identifier(identifier=True)

            test_domain.register(OrderPlaced)


class TestVersionOptionWithUpcaster:
    def test_upcaster_chain_off_version_option_event(self, test_domain):
        """The upcaster's `to_version` matches the `vN` in the type string."""

        class OrderPlaced(Event, part_of=Order, version=2):
            order_id = Identifier(identifier=True)
            currency = String(default="USD")

        test_domain.register(OrderPlaced)

        class UpcastOrderPlaced(
            Upcaster,
            event_type=OrderPlaced,
            from_version=1,
            to_version=2,
        ):
            def upcast(self, data: dict) -> dict:
                data.setdefault("currency", "EUR")
                return data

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
