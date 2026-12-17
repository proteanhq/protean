import pytest

from protean import Aggregate, Event, Upcaster
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import Float, Identifier, String


class Order(Aggregate, event_sourced=True):
    order_id = Identifier(identifier=True)
    status = String(default="draft")


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    amount = Float(required=True)
    currency = String(default="USD")


class UpcastOrderPlacedV1ToV2(
    Upcaster, event_type=OrderPlaced, from_version=1, to_version=2
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class TestUpcasterRegistration:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(UpcastOrderPlacedV1ToV2)
        test_domain.init(traverse=False)

    def test_upcaster_is_registered(self, test_domain):
        assert len(test_domain._upcasters) == 1

    def test_upcaster_meta_options(self, test_domain):
        upcaster_cls = test_domain._upcasters[0]
        assert upcaster_cls.meta_.event_type is OrderPlaced
        assert upcaster_cls.meta_.from_version == 1
        assert upcaster_cls.meta_.to_version == 2

    def test_upcaster_chain_is_built(self, test_domain):
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderPlaced.v1")

    def test_upcaster_chain_resolves_to_current_class(self, test_domain):
        resolved = test_domain._upcaster_chain.resolve_event_class(
            "Test.OrderPlaced.v1"
        )
        assert resolved is OrderPlaced


class MyUpcaster(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class TestUpcasterRegistrationWithClassKeywords:
    def test_class_keywords_set_the_upcaster_options(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)

        test_domain.register(MyUpcaster)

        test_domain.init(traverse=False)

        assert len(test_domain._upcasters) == 1
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderPlaced.v1")


class UpcasterWithoutEventType(Upcaster, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithoutFromVersion(Upcaster, event_type=OrderPlaced, to_version=2):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithoutToVersion(Upcaster, event_type=OrderPlaced, from_version=1):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithEqualVersions(
    Upcaster, event_type=OrderPlaced, from_version=1, to_version=1
):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterOfAnAggregate(Upcaster, event_type=Order, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithNegativeFromVersion(
    Upcaster, event_type=OrderPlaced, from_version=-1, to_version=2
):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithStringFromVersion(
    Upcaster, event_type=OrderPlaced, from_version="1", to_version=2
):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithBooleanFromVersion(
    Upcaster, event_type=OrderPlaced, from_version=True, to_version=2
):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithNegativeToVersion(
    Upcaster, event_type=OrderPlaced, from_version=2, to_version=-1
):
    def upcast(self, data: dict) -> dict:
        return data


class UpcasterWithStringToVersion(
    Upcaster, event_type=OrderPlaced, from_version=1, to_version="2"
):
    def upcast(self, data: dict) -> dict:
        return data


class TestUpcasterValidation:
    def test_error_missing_event_type(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must specify `event_type`"):
            test_domain.register(UpcasterWithoutEventType)

    def test_error_missing_from_version(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must specify `from_version`"):
            test_domain.register(UpcasterWithoutFromVersion)

    def test_error_missing_to_version(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must specify `to_version`"):
            test_domain.register(UpcasterWithoutToVersion)

    def test_error_same_from_and_to_version(self, test_domain):
        with pytest.raises(
            IncorrectUsageError, match="from_version and to_version must differ"
        ):
            test_domain.register(UpcasterWithEqualVersions)

    def test_error_event_type_not_an_event(self, test_domain):
        # A user who passed a string reference finds that form in the message.
        with pytest.raises(
            IncorrectUsageError,
            match="must be an Event class or a string reference to one",
        ):
            test_domain.register(UpcasterOfAnAggregate)

    # One loop runs the positive-integer check on `from_version` and `to_version`.
    # Each name has its own tests. When a mutation drops either name from the
    # loop, one of these tests fails.

    def test_error_negative_from_version(self, test_domain):
        # A negative version is truthy, so the "must specify" check accepts it and
        # the positive-integer check rejects it.
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(UpcasterWithNegativeFromVersion)

    def test_error_non_integer_from_version(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(UpcasterWithStringFromVersion)

    def test_error_boolean_from_version(self, test_domain):
        """``True`` is an ``int`` subclass, and the IR schema rejects it."""
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(UpcasterWithBooleanFromVersion)

    def test_error_negative_to_version(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(UpcasterWithNegativeToVersion)

    def test_error_non_integer_to_version(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="must be a positive integer"):
            test_domain.register(UpcasterWithStringToVersion)

    def test_base_upcaster_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError):
            Upcaster()
