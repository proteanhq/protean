from uuid import uuid4

import pytest

from protean.infra.causation import CausationNode
from protean.testing import assert_chain
from tests.tracing.elements import (
    ConfirmOrder,
    Order,
    OrderCommandHandler,
    OrderConfirmed,
    OrderPlaced,
    OrderPlacedAutoConfirmHandler,
    OrderShipped,
    PlaceOrder,
    ShipOrder,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order, event_sourced=True)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(OrderConfirmed, part_of=Order)
    test_domain.register(OrderShipped, part_of=Order)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(ConfirmOrder, part_of=Order)
    test_domain.register(ShipOrder, part_of=Order)
    test_domain.register(OrderCommandHandler, part_of=Order)
    test_domain.init(traverse=False)


@pytest.fixture
def order_id() -> str:
    return str(uuid4())


class TestCorrelationTrace:
    @pytest.mark.eventstore
    def test_returns_empty_list_for_unknown_correlation_id(self, test_domain):
        chain = test_domain.correlation_trace("nonexistent-correlation-id")
        assert chain == []

    @pytest.mark.eventstore
    def test_single_command_event_chain(self, test_domain, order_id):
        correlation_id = f"trace-single-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)

        assert len(chain) == 2
        assert all(isinstance(node, CausationNode) for node in chain)

        assert chain[0].kind == "COMMAND"
        assert chain[0].message_type == PlaceOrder.__type__
        assert chain[1].kind == "EVENT"
        assert chain[1].message_type == OrderPlaced.__type__

    @pytest.mark.eventstore
    def test_nodes_have_expected_fields(self, test_domain, order_id):
        correlation_id = f"trace-fields-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) >= 1

        for node in chain:
            assert node.message_id is not None
            assert node.message_type is not None
            assert node.kind in ("COMMAND", "EVENT")
            assert node.stream is not None

    @pytest.mark.eventstore
    def test_chain_parent_before_children(self, test_domain, order_id):
        correlation_id = f"trace-order-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2
        assert chain[0].kind == "COMMAND"
        assert chain[1].kind == "EVENT"


class TestSagaChainTrace:
    @pytest.fixture(autouse=True)
    def register_auto_confirm(self, test_domain):
        test_domain.register(OrderPlacedAutoConfirmHandler, part_of=Order)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_saga_chain_captures_all_events(self, test_domain, order_id):
        # In the sync path, the auto-confirm handler fires during the UoW commit.
        correlation_id = f"trace-saga-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)

        assert len(chain) >= 3

        types = [node.message_type for node in chain]
        assert PlaceOrder.__type__ in types
        assert OrderPlaced.__type__ in types
        assert OrderConfirmed.__type__ in types

    @pytest.mark.eventstore
    def test_saga_chain_root_is_command(self, test_domain, order_id):
        correlation_id = f"trace-saga-root-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) >= 1
        assert chain[0].kind == "COMMAND"
        assert chain[0].message_type == PlaceOrder.__type__


class TestAssertChain:
    @pytest.mark.eventstore
    def test_assert_chain_passes_on_match(self, test_domain, order_id):
        correlation_id = f"assert-pass-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2

        assert_chain(chain, [PlaceOrder, OrderPlaced])

    @pytest.mark.eventstore
    def test_assert_chain_with_string_types(self, test_domain, order_id):
        correlation_id = f"assert-str-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2

        assert_chain(
            chain,
            [PlaceOrder.__type__, OrderPlaced.__type__],
        )

    @pytest.mark.eventstore
    def test_assert_chain_fails_on_wrong_order(self, test_domain, order_id):
        correlation_id = f"assert-order-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2

        with pytest.raises(AssertionError, match="Chain mismatch"):
            assert_chain(chain, [OrderPlaced, PlaceOrder])

    @pytest.mark.eventstore
    def test_assert_chain_fails_on_wrong_length(self, test_domain, order_id):
        correlation_id = f"assert-len-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2

        with pytest.raises(AssertionError, match="Chain mismatch"):
            assert_chain(chain, [PlaceOrder])

    def test_assert_chain_with_empty_chain(self):
        assert_chain([], [])

    def test_assert_chain_empty_chain_nonempty_expected_fails(self):
        with pytest.raises(AssertionError, match="Chain mismatch"):
            assert_chain([], ["SomeCommand"])

    @pytest.mark.eventstore
    def test_assert_chain_mixed_strings_and_classes(self, test_domain, order_id):
        correlation_id = f"assert-mix-{uuid4().hex[:8]}"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            correlation_id=correlation_id,
        )

        chain = test_domain.correlation_trace(correlation_id)
        assert len(chain) == 2

        assert_chain(chain, [PlaceOrder, OrderPlaced.__type__])
