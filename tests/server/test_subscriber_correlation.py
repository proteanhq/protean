from uuid import uuid4

import pytest

from protean.core.subscriber import BaseSubscriber
from protean.server import Engine
from protean.server.engine import _extract_correlation_id
from protean.utils.eventing import Message
from protean.utils.globals import g
from tests.tracing.elements import (
    ConfirmOrder,
    Order,
    OrderCommandHandler,
    OrderConfirmed,
    OrderPlaced,
    OrderShipped,
    PlaceOrder,
    ShipOrder,
)


def _register_and_init(test_domain, subscriber_cls, stream: str = "external_orders"):
    test_domain.register(Order, event_sourced=True)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(OrderConfirmed, part_of=Order)
    test_domain.register(OrderShipped, part_of=Order)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(ConfirmOrder, part_of=Order)
    test_domain.register(ShipOrder, part_of=Order)
    test_domain.register(OrderCommandHandler, part_of=Order)
    test_domain.register(subscriber_cls, stream=stream)
    test_domain.init(traverse=False)


def _read_commands(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}:command-{order_id}"
    return test_domain.event_store.read(stream)


def _read_events(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}-{order_id}"
    return test_domain.event_store.read(stream)


def _external_message_with_correlation(
    order_id: str, customer: str, amount: float, correlation_id: str
) -> dict:
    """Build a message dict in Protean's external message format."""
    return {
        "data": {
            "order_id": order_id,
            "customer": customer,
            "amount": amount,
        },
        "metadata": {
            "domain": {
                "correlation_id": correlation_id,
            },
        },
    }


def _external_message_without_correlation(
    order_id: str, customer: str, amount: float
) -> dict:
    """Build a plain dict with no Protean metadata, as a foreign system sends it."""
    return {
        "order_id": order_id,
        "customer": customer,
        "amount": amount,
    }


class PlaceOrderSubscriber(BaseSubscriber):
    """Places an order from an external broker message."""

    def __call__(self, data: dict) -> None:
        from protean.utils.globals import current_domain

        # Protean's external format nests the payload under "data". A foreign
        # message is the payload itself.
        payload = data.get("data", data)
        current_domain.process(
            PlaceOrder(
                order_id=payload["order_id"],
                customer=payload["customer"],
                amount=payload["amount"],
            ),
            asynchronous=False,
        )


class MultiCommandSubscriber(BaseSubscriber):
    """Places and confirms an order from one external broker message."""

    def __call__(self, data: dict) -> None:
        from protean.utils.globals import current_domain

        payload = data.get("data", data)
        current_domain.process(
            PlaceOrder(
                order_id=payload["order_id"],
                customer=payload["customer"],
                amount=payload["amount"],
            ),
            asynchronous=False,
        )
        current_domain.process(
            ConfirmOrder(order_id=payload["order_id"]),
            asynchronous=False,
        )


_captured: list[dict] = []


class CorrelationCapturingSubscriber(BaseSubscriber):
    """Records the correlation id and message id of the message in context."""

    def __call__(self, data: dict) -> None:
        ctx = g.get("message_in_context")
        if ctx is not None:
            _captured.append(
                {
                    "correlation_id": ctx.metadata.domain.correlation_id,
                    "message_id": ctx.metadata.headers.id,
                }
            )


@pytest.fixture(autouse=True)
def clear_captured():
    yield
    _captured.clear()


class TestExternalCorrelationIdBridging:
    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_correlation_id_from_external_message_flows_to_command_and_events(
        self, test_domain
    ):
        _register_and_init(test_domain, PlaceOrderSubscriber)
        engine = Engine(domain=test_domain, test_mode=True)

        order_id = str(uuid4())
        ext_corr_id = "upstream-service-corr-001"
        broker_msg_id = "broker-assigned-id-789"
        message = _external_message_with_correlation(
            order_id, "Alice", 99.0, ext_corr_id
        )

        result = await engine.handle_broker_message(
            PlaceOrderSubscriber,
            message,
            message_id=broker_msg_id,
            stream="external_orders",
        )
        assert result is True

        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        assert commands[0].metadata.domain.correlation_id == ext_corr_id
        assert commands[0].metadata.domain.causation_id == broker_msg_id

        events = _read_events(test_domain, order_id)
        assert len(events) >= 1
        for evt in events:
            assert evt.metadata.domain.correlation_id == ext_corr_id

    @pytest.mark.asyncio
    async def test_correlation_id_set_on_stub_message_context(self, test_domain):
        _register_and_init(test_domain, CorrelationCapturingSubscriber)
        engine = Engine(domain=test_domain, test_mode=True)

        ext_corr_id = "upstream-corr-ctx-test"
        message = _external_message_with_correlation(
            str(uuid4()), "Carol", 50.0, ext_corr_id
        )

        await engine.handle_broker_message(
            CorrelationCapturingSubscriber,
            message,
            message_id="broker-msg-300",
            stream="external_orders",
        )

        assert len(_captured) == 1
        assert _captured[0]["correlation_id"] == ext_corr_id


class TestAutoGeneratedCorrelationIdForBrokerMessages:
    @pytest.mark.asyncio
    async def test_auto_generated_ids_differ_across_messages(self, test_domain):
        _register_and_init(test_domain, CorrelationCapturingSubscriber)
        engine = Engine(domain=test_domain, test_mode=True)

        for i in range(3):
            message = _external_message_without_correlation(
                str(uuid4()), f"User{i}", 10.0
            )
            await engine.handle_broker_message(
                CorrelationCapturingSubscriber,
                message,
                message_id=f"broker-msg-60{i}",
                stream="external_orders",
            )

        assert len(_captured) == 3
        for captured in _captured:
            assert isinstance(captured["correlation_id"], str)
            assert len(captured["correlation_id"]) > 0
        corr_ids = {c["correlation_id"] for c in _captured}
        assert len(corr_ids) == 3, "Each message should get a unique correlation_id"


class TestMultipleProcessCallsShareCorrelation:
    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_multiple_commands_share_correlation_id(self, test_domain):
        _register_and_init(test_domain, MultiCommandSubscriber)
        engine = Engine(domain=test_domain, test_mode=True)

        order_id = str(uuid4())
        ext_corr_id = "multi-cmd-corr-001"
        message = _external_message_with_correlation(
            order_id, "Grace", 500.0, ext_corr_id
        )

        result = await engine.handle_broker_message(
            MultiCommandSubscriber,
            message,
            message_id="broker-msg-700",
            stream="external_orders",
        )
        assert result is True

        commands = _read_commands(test_domain, order_id)
        assert [c.metadata.headers.type for c in commands] == [
            PlaceOrder.__type__,
            ConfirmOrder.__type__,
        ]
        for cmd in commands:
            assert cmd.metadata.domain.correlation_id == ext_corr_id

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2
        for evt in events:
            assert evt.metadata.domain.correlation_id == ext_corr_id

    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_multiple_commands_auto_gen_share_same_correlation(self, test_domain):
        _register_and_init(test_domain, MultiCommandSubscriber)
        engine = Engine(domain=test_domain, test_mode=True)

        order_id = str(uuid4())
        message = _external_message_without_correlation(order_id, "Hank", 250.0)

        await engine.handle_broker_message(
            MultiCommandSubscriber,
            message,
            message_id="broker-msg-800",
            stream="external_orders",
        )

        commands = _read_commands(test_domain, order_id)
        assert [c.metadata.headers.type for c in commands] == [
            PlaceOrder.__type__,
            ConfirmOrder.__type__,
        ]
        auto_corr_id = commands[0].metadata.domain.correlation_id
        assert isinstance(auto_corr_id, str)
        assert len(auto_corr_id) > 0
        assert commands[1].metadata.domain.correlation_id == auto_corr_id

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2
        for evt in events:
            assert evt.metadata.domain.correlation_id == auto_corr_id


class TestExtractCorrelationIdHelper:
    @pytest.mark.parametrize(
        "msg, expected",
        [
            (
                {
                    "data": {"foo": "bar"},
                    "metadata": {"domain": {"correlation_id": "ext-corr-123"}},
                },
                "ext-corr-123",
            ),
            (
                {
                    "data": {"foo": "bar"},
                    "metadata": {"correlation_id": "meta-corr-456"},
                },
                "meta-corr-456",
            ),
            (
                {"data": {"foo": "bar"}, "correlation_id": "top-corr-789"},
                "top-corr-789",
            ),
            (
                {
                    "metadata": {
                        "domain": {"correlation_id": "deep"},
                        "correlation_id": "shallow",
                    },
                    "correlation_id": "top",
                },
                "deep",
            ),
            (
                {"metadata": {"correlation_id": "shallow"}, "correlation_id": "top"},
                "shallow",
            ),
            ({"metadata": {"domain": {"correlation_id": 12345}}}, "12345"),
            (
                {
                    "metadata": {
                        "domain": {"correlation_id": "  "},
                        "correlation_id": "valid-fallback",
                    },
                },
                "valid-fallback",
            ),
        ],
        ids=[
            "metadata_domain",
            "metadata",
            "top_level",
            "prefers_metadata_domain",
            "falls_back_to_metadata",
            "coerces_non_string",
            "skips_blank_and_falls_back",
        ],
    )
    def test_extracts_correlation_id(self, msg, expected):
        """The first non-blank id wins: metadata.domain, then metadata, then top level."""
        assert _extract_correlation_id(msg) == expected

    @pytest.mark.parametrize(
        "msg",
        [
            {"data": {"foo": "bar"}},
            {"metadata": {"domain": {"correlation_id": None}}},
            {},
            {"metadata": {"headers": {"id": "msg-1"}}},
            {"metadata": {"domain": {"correlation_id": ""}}},
            {"metadata": {"domain": {"correlation_id": "   "}}},
        ],
        ids=[
            "no_metadata_key",
            "correlation_is_none",
            "empty_dict",
            "domain_missing",
            "empty_string",
            "whitespace_only",
        ],
    )
    def test_generates_new_when_no_usable_id(self, msg):
        result = _extract_correlation_id(msg)
        assert isinstance(result, str)
        assert result.strip() != ""

    def test_generates_unique_ids(self):
        ids = {_extract_correlation_id({}) for _ in range(10)}
        assert len(ids) == 10
