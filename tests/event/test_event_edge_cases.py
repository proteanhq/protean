import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.exceptions import IncorrectUsageError
from protean.ir.diagnostics import DiagnosticCode


class Order(BaseAggregate):
    name: str | None = None


class OrderPlaced(BaseEvent):
    order_id: str | None = None
    name: str | None = None


class UnregisteredEvent(BaseEvent):
    data: str | None = None


class TestEventKeywordOnlyConstruction:
    def test_non_dict_positional_arg_raises_type_error(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError) as exc_info:
            OrderPlaced("not a dict")
        assert str(exc_info.value) == (
            "OrderPlaced takes keyword arguments only. "
            "Build it from a dict of values as OrderPlaced(**(template | {...}))."
        )

    def test_dict_positional_arg_with_kwargs_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError) as exc_info:
            OrderPlaced({"order_id": "123"}, name="Test")
        assert str(exc_info.value) == (
            "OrderPlaced takes keyword arguments only. "
            "Build it from a dict of values as OrderPlaced(**(template | {...}))."
        )

    def test_expected_version_keyword_is_kept(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        event = OrderPlaced(order_id="123", _expected_version=4)
        assert event._expected_version == 4

    def test_expected_version_keyword_of_minus_one_is_kept(self, test_domain):
        """`-1` means the stream must be empty."""
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        event = OrderPlaced(order_id="123", _expected_version=-1)
        assert event._expected_version == -1


class TestUnregisteredEvent:
    def test_unregistered_event_raises_a_not_registered_error(self):
        with pytest.raises(IncorrectUsageError) as exc_info:
            UnregisteredEvent(data="test")
        assert exc_info.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED
        assert "is not registered in a domain" in str(exc_info.value)
