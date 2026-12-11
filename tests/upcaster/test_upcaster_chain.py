import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import ConfigurationError
from protean.fields import Float, Identifier, String


class Order(BaseAggregate):
    order_id = Identifier(identifier=True)
    status = String(default="draft")


class OrderPlacedV3(BaseEvent):
    """Current OrderPlaced schema, which older stored payloads upcast to."""

    __version__ = 3
    order_id = Identifier(required=True)
    total_amount = Float(required=True)
    currency = String(required=True)


class OrderShipped(BaseEvent):
    """Target of one upcast step, from version 1 to version 2."""

    __version__ = 2
    order_id = Identifier(required=True)
    tracking_number = String(required=True)
    carrier = String(default="unknown")


class UpcastOrderPlacedV1ToV2(BaseUpcaster):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(BaseUpcaster):
    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data


class UpcastOrderShippedV1ToV2(BaseUpcaster):
    def upcast(self, data: dict) -> dict:
        data["carrier"] = "unknown"
        return data


class TestSingleStepChain:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderShipped, part_of=Order)
        test_domain.upcaster(
            UpcastOrderShippedV1ToV2,
            event_type=OrderShipped,
            from_version=1,
            to_version=2,
        )
        test_domain.init(traverse=False)

    def test_chain_is_built(self, test_domain):
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderShipped.v1")

    def test_chain_resolves_to_current_class(self, test_domain):
        cls = test_domain._upcaster_chain.resolve_event_class("Test.OrderShipped.v1")
        assert cls is OrderShipped

    def test_upcast_transforms_data(self, test_domain):
        data = {"order_id": "123", "tracking_number": "TRACK-1"}
        result = test_domain._upcaster_chain.upcast("Test.OrderShipped", 1, data)
        assert result["carrier"] == "unknown"
        assert result["order_id"] == "123"

    def test_current_version_not_in_chain(self, test_domain):
        assert not test_domain._upcaster_chain.needs_upcasting("Test.OrderShipped.v2")


class TestMultiStepChain:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlacedV3, part_of=Order)
        test_domain.upcaster(
            UpcastOrderPlacedV1ToV2,
            event_type=OrderPlacedV3,
            from_version=1,
            to_version=2,
        )
        test_domain.upcaster(
            UpcastOrderPlacedV2ToV3,
            event_type=OrderPlacedV3,
            from_version=2,
            to_version=3,
        )
        test_domain.init(traverse=False)

    def test_v1_chain_exists(self, test_domain):
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderPlacedV3.v1")

    def test_v2_chain_exists(self, test_domain):
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderPlacedV3.v2")

    def test_v1_upcast_applies_both_steps(self, test_domain):
        data = {"order_id": "123", "amount": 99.99}
        result = test_domain._upcaster_chain.upcast("Test.OrderPlacedV3", 1, data)
        assert result["currency"] == "USD"
        assert result["total_amount"] == 99.99
        assert "amount" not in result

    def test_v2_upcast_applies_one_step(self, test_domain):
        data = {"order_id": "123", "amount": 99.99, "currency": "EUR"}
        result = test_domain._upcaster_chain.upcast("Test.OrderPlacedV3", 2, data)
        assert result["total_amount"] == 99.99
        assert result["currency"] == "EUR"  # Kept from the v2 payload.
        assert "amount" not in result

    def test_both_old_versions_resolve_to_current_class(self, test_domain):
        cls_v1 = test_domain._upcaster_chain.resolve_event_class(
            "Test.OrderPlacedV3.v1"
        )
        cls_v2 = test_domain._upcaster_chain.resolve_event_class(
            "Test.OrderPlacedV3.v2"
        )
        assert cls_v1 is OrderPlacedV3
        assert cls_v2 is OrderPlacedV3


class TestNoUpcasting:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderShipped, part_of=Order)
        test_domain.init(traverse=False)

    def test_no_chain_for_current_version(self, test_domain):
        assert not test_domain._upcaster_chain.needs_upcasting("Test.OrderShipped.v2")

    def test_resolve_returns_none(self, test_domain):
        assert (
            test_domain._upcaster_chain.resolve_event_class("Test.OrderShipped.v2")
            is None
        )

    def test_upcast_returns_data_unchanged(self, test_domain):
        data = {"order_id": "123", "tracking_number": "T1"}
        result = test_domain._upcaster_chain.upcast("Test.OrderShipped", 2, data)
        assert result == data


class TestDuplicateUpcaster:
    def test_error_on_duplicate_from_version(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderShipped, part_of=Order)

        test_domain.upcaster(
            UpcastOrderShippedV1ToV2,
            event_type=OrderShipped,
            from_version=1,
            to_version=2,
        )

        class DuplicateUpcaster(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        test_domain.upcaster(
            DuplicateUpcaster,
            event_type=OrderShipped,
            from_version=1,
            to_version=2,
        )

        with pytest.raises(ConfigurationError, match="Duplicate upcaster"):
            test_domain.init(traverse=False)


class TestCycleDetection:
    def test_error_on_cycle(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderShipped, part_of=Order)

        class CycleA(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        class CycleB(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        test_domain.upcaster(
            CycleA, event_type=OrderShipped, from_version=1, to_version=2
        )
        test_domain.upcaster(
            CycleB, event_type=OrderShipped, from_version=2, to_version=1
        )

        with pytest.raises(ConfigurationError, match="does not converge"):
            test_domain.init(traverse=False)


class TestNonConvergentChain:
    def test_error_on_multiple_terminal_versions(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlacedV3, part_of=Order)

        class BranchA(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        class BranchB(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        # The chains 1 to 2 and 10 to 3 end at two different versions.
        test_domain.upcaster(
            BranchA, event_type=OrderPlacedV3, from_version=1, to_version=2
        )
        test_domain.upcaster(
            BranchB, event_type=OrderPlacedV3, from_version=10, to_version=3
        )

        with pytest.raises(ConfigurationError, match="does not converge"):
            test_domain.init(traverse=False)


class TestChainDoesNotReachCurrentVersion:
    def test_error_when_terminal_version_has_no_event(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderShipped, part_of=Order)

        class WrongTarget(BaseUpcaster):
            def upcast(self, data: dict) -> dict:
                return data

        # No event is registered at version 99.
        test_domain.upcaster(
            WrongTarget, event_type=OrderShipped, from_version=1, to_version=99
        )

        with pytest.raises(
            ConfigurationError, match="no event is registered with type string"
        ):
            test_domain.init(traverse=False)
