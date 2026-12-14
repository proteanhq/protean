import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.core.query import BaseQuery
from protean.core.query_handler import BaseQueryHandler
from protean.domain.context import has_domain_context
from protean.fields import Identifier, String
from protean.utils.globals import current_domain, g
from protean.utils.mixins import handle, read


class Order(BaseAggregate):
    order_id = Identifier(identifier=True)
    customer_name = String()
    status = String(default="pending")

    def place(self) -> None:
        self.raise_(
            OrderPlaced(order_id=self.order_id, customer_name=self.customer_name)
        )

    def confirm(self) -> None:
        self.status = "confirmed"
        self.raise_(OrderConfirmed(order_id=self.order_id))


class OrderPlaced(BaseEvent):
    order_id = Identifier()
    customer_name = String()


class OrderConfirmed(BaseEvent):
    order_id = Identifier()


class PlaceOrder(BaseCommand):
    order_id = Identifier(identifier=True)
    customer_name = String()


class FailingCommand(BaseCommand):
    order_id = Identifier(identifier=True)


class PlaceOrderHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = Order(order_id=command.order_id, customer_name=command.customer_name)
        order.place()
        repo.add(order)


class FailingCommandHandler(BaseCommandHandler):
    @handle(FailingCommand)
    def handle_failing(self, command: FailingCommand) -> None:
        raise ValueError("Something went wrong")


class OrderEventHandler(BaseEventHandler):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        pass

    @handle(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        pass


class OrderSummary(BaseProjection):
    order_id = Identifier(identifier=True)
    customer_name = String()
    status = String()


class OrderSummaryProjector(BaseProjector):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        pass


class GetOrderById(BaseQuery):
    order_id = Identifier(required=True)


class OrderQueryHandler(BaseQueryHandler):
    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById) -> dict:
        return {"order_id": query.order_id, "status": "pending"}


def _access_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.access"]


class TestCommandEmitsWideEvent:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderConfirmed, part_of=Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.register(PlaceOrderHandler, part_of=Order)
        # Without an event handler, test_domain.init() reports a configuration error.
        test_domain.register(OrderEventHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_command_emits_wide_event_on_success(self, test_domain, caplog):
        order_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(PlaceOrder(order_id=order_id, customer_name="John Doe"))

        records = _access_records(caplog)
        assert len(records) >= 1, (
            f"Expected at least one access log record, got: "
            f"{[r.getMessage() for r in caplog.records]}"
        )

        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1
        record = cmd_records[0]

        assert "access.handler_completed" in record.getMessage()
        assert record.kind == "command"
        assert record.handler == "PlaceOrderHandler.handle_place_order"
        assert record.status == "ok"
        assert record.duration_ms > 0
        assert record.aggregate == "Order"
        assert record.message_type is not None
        assert record.uow_outcome == "committed"
        assert record.levelno == logging.INFO


class TestCommandEmitsWideEventOnFailure:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(FailingCommand, part_of=Order)
        test_domain.register(FailingCommandHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_command_emits_wide_event_on_failure(self, test_domain, caplog):
        order_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with pytest.raises(ValueError, match="Something went wrong"):
                test_domain.process(FailingCommand(order_id=order_id))

        records = _access_records(caplog)
        assert len(records) >= 1

        record = records[0]
        assert "access.handler_failed" in record.getMessage()
        assert record.status == "failed"
        assert record.error_type == "ValueError"
        assert record.error_message == "Something went wrong"
        assert record.levelno == logging.ERROR
        assert record.exc_info is not None
        assert record.uow_outcome == "rolled_back"


class TestEventHandlerEmitsWideEventPerMethod:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderConfirmed, part_of=Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.register(PlaceOrderHandler, part_of=Order)
        test_domain.register(OrderEventHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_event_handler_emits_wide_event_per_method(self, test_domain, caplog):
        order_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(PlaceOrder(order_id=order_id, customer_name="Jane Doe"))

        records = _access_records(caplog)
        event_handler_records = [r for r in records if r.kind == "event"]
        assert len(event_handler_records) >= 1

        for record in event_handler_records:
            assert "access.handler_completed" in record.getMessage()
            assert record.status == "ok"
            assert record.duration_ms >= 0


class TestQueryEmitsWideEvent:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrderById, part_of=OrderSummary)
        test_domain.register(OrderQueryHandler, part_of=OrderSummary)
        test_domain.init(traverse=False)

    def test_query_emits_wide_event(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            result = test_domain.dispatch(GetOrderById(order_id="order-42"))

        assert result == {"order_id": "order-42", "status": "pending"}

        records = _access_records(caplog)
        assert len(records) >= 1

        record = records[0]
        assert "access.handler_completed" in record.getMessage()
        assert record.kind == "query"
        assert record.status == "ok"
        assert record.duration_ms >= 0
        assert record.uow_outcome == "no_uow"


class TestProjectorEmitsWideEvent:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderConfirmed, part_of=Order)
        test_domain.register(OrderSummary)
        test_domain.register(
            OrderSummaryProjector,
            projector_for=OrderSummary,
            aggregates=[Order],
        )
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.register(PlaceOrderHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_projector_emits_wide_event(self, test_domain, caplog):
        order_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PlaceOrder(order_id=order_id, customer_name="Projector Test")
            )

        records = _access_records(caplog)
        projector_records = [r for r in records if r.kind == "projector"]
        assert len(projector_records) >= 1

        record = projector_records[0]
        assert "access.handler_completed" in record.getMessage()
        assert record.status == "ok"
        assert record.duration_ms >= 0


class TestCorrelationAndCausationPresent:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderConfirmed, part_of=Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.register(PlaceOrderHandler, part_of=Order)
        test_domain.register(OrderEventHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_correlation_and_causation_present(self, test_domain, caplog):
        order_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PlaceOrder(order_id=order_id, customer_name="Corr Test")
            )

        records = _access_records(caplog)
        assert len(records) >= 1

        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1
        assert cmd_records[0].correlation_id != ""

        event_records = [r for r in records if r.kind == "event"]
        if event_records:
            assert event_records[0].correlation_id != ""

    def test_event_handler_wide_event_inherits_command_correlation_id(
        self, test_domain, caplog
    ):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PlaceOrder(order_id=str(uuid4()), customer_name="Corr Test")
            )

        records = _access_records(caplog)
        [cmd_record] = [r for r in records if r.kind == "command"]
        event_records = [r for r in records if r.kind == "event"]
        assert event_records

        for record in event_records:
            assert record.correlation_id == cmd_record.correlation_id


class TestAccessLogEmissionFailureSafety:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderConfirmed, part_of=Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.register(PlaceOrderHandler, part_of=Order)
        test_domain.register(OrderEventHandler, part_of=Order)
        test_domain.init(traverse=False)

    def test_emission_failure_does_not_crash_handler(self, test_domain, caplog):
        from unittest.mock import patch

        order_id = str(uuid4())
        with (
            caplog.at_level(logging.DEBUG, logger="protean.access"),
            patch(
                "protean.utils.logging._emit_wide_event",
                side_effect=RuntimeError("broken emission"),
            ),
        ):
            test_domain.process(
                PlaceOrder(order_id=order_id, customer_name="Safe Test")
            )

        # process() returned without raising, so it swallowed the emission error.
        assert _access_records(caplog) == []


class TestAccessLogHelperFallbacks:
    @pytest.mark.no_test_domain
    def test_get_correlation_context_without_domain(self):
        from protean.utils.logging import _get_correlation_context

        assert not has_domain_context()
        corr, caus = _get_correlation_context()
        assert corr == ""
        assert caus == ""

    def test_get_correlation_context_without_message_in_context(self, test_domain):
        from protean.utils.logging import _get_correlation_context

        with test_domain.domain_context():
            assert _get_correlation_context() == ("", "")

    def test_get_correlation_context_for_a_message_without_metadata(self, test_domain):
        from protean.utils.logging import _get_correlation_context

        with test_domain.domain_context():
            g.message_in_context = SimpleNamespace(metadata=None)
            assert _get_correlation_context() == ("", "")

    @pytest.mark.no_test_domain
    def test_read_access_log_counters_without_domain(self):
        from protean.utils.logging import _read_access_log_counters

        events, ops, outcome = _read_access_log_counters()
        assert events == []
        assert ops == {"loads": 0, "saves": 0}
        assert outcome == "no_uow"

    @pytest.mark.no_test_domain
    def test_get_slow_handler_threshold_without_domain(self):
        from protean.utils.logging import _get_slow_handler_threshold

        threshold = _get_slow_handler_threshold()
        assert threshold == 500.0

    def test_extract_aggregate_info_with_bare_object(self):
        from protean.utils.logging import _extract_aggregate_info

        # A bare object has neither ``meta_`` nor ``_metadata``.
        agg, agg_id = _extract_aggregate_info(object(), type)
        assert agg == ""
        assert agg_id == ""


class TestReadAccessLogCounters:
    def test_counters_are_read_from_g(self, test_domain):
        from protean.utils.globals import g
        from protean.utils.logging import _read_access_log_counters

        with test_domain.domain_context():
            g._access_log_events_raised = ["Registered"]
            g._access_log_repo_loads = 2
            g._access_log_repo_saves = 1
            g._access_log_uow_outcome = "committed"

            events, ops, outcome = _read_access_log_counters()

        assert events == ["Registered"]
        assert ops == {"loads": 2, "saves": 1}
        assert outcome == "committed"

    def test_a_counter_that_is_not_a_list_raises(self, test_domain):
        from protean.utils.globals import g
        from protean.utils.logging import _read_access_log_counters

        with test_domain.domain_context():
            g._access_log_events_raised = 42

            with pytest.raises(TypeError):
                _read_access_log_counters()
