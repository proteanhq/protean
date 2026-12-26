"""``[logging.access] scope`` decides which processes log a completed handler run."""

import logging
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Subscriber,
)
from protean.core.projector import on
from protean.domain.context import has_domain_context
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.integrations.fastapi import DomainContextMiddleware
from protean.server import Engine
from protean.utils.globals import current_domain
from protean.utils.logging import _mark_serving, get_logging_config_value
from protean.utils.mixins import handle, read


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    customer_name = String()


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier()
    customer_name = String()


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)
    customer_name = String()


class RejectOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)


class AuditOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(order_id=command.order_id, customer_name=command.customer_name)
        order.raise_(
            OrderPlaced(order_id=order.order_id, customer_name=order.customer_name)
        )
        current_domain.repository_for(Order).add(order)

    @handle(RejectOrder)
    def reject(self, command: RejectOrder) -> None:
        raise ValueError("order rejected")

    @handle(AuditOrder)
    def audit(self, command: AuditOrder) -> None:
        time.sleep(0.02)


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def notify(self, event: OrderPlaced) -> None:
        pass


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String()


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderPlaced)
    def add_summary(self, event: OrderPlaced) -> None:
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(order_id=event.order_id, customer_name=event.customer_name)
        )


class GetOrder(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class AuditSummary(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class OrderQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrder)
    def get(self, query: GetOrder) -> str:
        return query.order_id

    @read(AuditSummary)
    def audit(self, query: AuditSummary) -> None:
        time.sleep(0.02)


class CartSubscriber(Subscriber, stream="carts"):
    def __call__(self, payload: dict) -> None:
        current_domain.process(_place(payload["order_id"]), asynchronous=False)


class RejectingSubscriber(Subscriber, stream="rejected_carts"):
    def __call__(self, payload: dict) -> None:
        raise ValueError("cart rejected")


ELEMENTS = (
    Order,
    OrderPlaced,
    PlaceOrder,
    RejectOrder,
    AuditOrder,
    OrderCommandHandler,
    OrderEventHandler,
    OrderSummary,
    OrderSummaryProjector,
    GetOrder,
    AuditSummary,
    OrderQueryHandler,
    CartSubscriber,
    RejectingSubscriber,
)

SYNC_HANDLERS = [
    "OrderCommandHandler.place",
    "OrderEventHandler.notify",
    "OrderSummaryProjector.add_summary",
]


def _place(order_id: str = "order-1") -> PlaceOrder:
    return PlaceOrder(order_id=order_id, customer_name="Ada")


def _completed_handlers(caplog) -> list[str]:
    """Return the handler of each INFO access line, sorted."""
    return sorted(
        r.handler
        for r in caplog.records
        if r.name == "protean.access"
        and r.levelno == logging.INFO
        and r.getMessage() == "access.handler_completed"
    )


@pytest.fixture(autouse=True)
def capture_access_lines(caplog):
    caplog.set_level(logging.INFO, logger="protean.access")
    caplog.set_level(logging.INFO, logger="protean.perf")


@pytest.fixture
def domain(test_domain):
    test_domain.config["logging"]["access"]["scope"] = "server"
    test_domain.config["command_processing"] = "sync"
    test_domain.config["event_processing"] = "sync"
    for element in ELEMENTS:
        test_domain.register(element)
    test_domain.init(traverse=False)
    return test_domain


class TestScript:
    def test_server_scope_logs_no_completed_run(self, domain, caplog):
        domain.process(_place())
        assert domain.dispatch(GetOrder(order_id="order-1")) == "order-1"

        assert domain.repository_for(OrderSummary).get("order-1")
        assert _completed_handlers(caplog) == []

    @pytest.mark.parametrize(
        "access",
        [{"scope": "always"}, {}, None],
        ids=["always", "no-scope", "no-table"],
    )
    def test_always_and_unset_log_every_completed_run(self, domain, caplog, access):
        if access is None:
            del domain.config["logging"]["access"]
        else:
            domain.config["logging"]["access"] = access

        domain.process(_place())
        domain.dispatch(GetOrder(order_id="order-1"))

        assert _completed_handlers(caplog) == sorted(
            [*SYNC_HANDLERS, "OrderQueryHandler.get"]
        )

    def test_the_default_scope_is_always(self, test_domain):
        assert test_domain.config["logging"]["access"] == {"scope": "always"}

    def test_server_scope_keeps_the_failed_run(self, domain, caplog):
        with pytest.raises(ValueError, match="order rejected"):
            domain.process(RejectOrder(order_id="order-1"))

        [record] = [r for r in caplog.records if r.name == "protean.access"]
        assert record.levelno == logging.ERROR
        assert record.getMessage() == "access.handler_failed"

    def test_server_scope_keeps_the_slow_run(self, domain, caplog):
        domain.config["logging"]["slow_handler_threshold_ms"] = 5

        domain.process(AuditOrder(order_id="order-1"))

        lines = [
            (r.name, r.levelno, r.getMessage())
            for r in caplog.records
            if r.name in ("protean.access", "protean.perf")
        ]
        assert lines == [
            ("protean.access", logging.WARNING, "access.handler_completed"),
            ("protean.perf", logging.WARNING, "slow_handler"),
        ]


@pytest.mark.no_test_domain
@pytest.mark.filterwarnings("ignore:Working outside of domain context")
class TestQueryOutsideADomainContext:
    @pytest.fixture
    def domain(self):
        assert not has_domain_context()
        domain = Domain(name="Orders")
        domain.config["logging"]["access"]["scope"] = "server"
        for element in ELEMENTS:
            domain.register(element)
        domain.init(traverse=False)
        yield domain
        domain.close()

    def test_server_scope_logs_no_completed_query(self, domain, caplog):
        assert domain.dispatch(GetOrder(order_id="order-1")) == "order-1"

        assert _completed_handlers(caplog) == []

    def test_always_logs_the_completed_query(self, domain, caplog):
        domain.config["logging"]["access"]["scope"] = "always"

        domain.dispatch(GetOrder(order_id="order-1"))

        assert _completed_handlers(caplog) == ["OrderQueryHandler.get"]

    def test_a_serving_process_logs_the_completed_query(self, domain, caplog):
        with _mark_serving():
            domain.dispatch(GetOrder(order_id="order-1"))

        assert _completed_handlers(caplog) == ["OrderQueryHandler.get"]

    def test_server_scope_keeps_the_slow_query(self, domain, caplog):
        domain.config["logging"]["slow_handler_threshold_ms"] = 5

        domain.dispatch(AuditSummary(order_id="order-1"))

        lines = [
            (r.name, r.levelno, r.getMessage())
            for r in caplog.records
            if r.name in ("protean.access", "protean.perf")
        ]
        assert lines == [
            ("protean.access", logging.WARNING, "access.handler_completed"),
            ("protean.perf", logging.WARNING, "slow_handler"),
        ]

    def test_the_config_is_not_read_after_the_dispatch(self, domain):
        domain.config["logging"]["slow_handler_threshold_ms"] = 5

        domain.dispatch(GetOrder(order_id="order-1"))

        assert get_logging_config_value("slow_handler_threshold_ms", 500) == 500


class TestEngine:
    def test_a_message_run_logs_one_line_per_handler(self, domain, caplog):
        domain.config["command_processing"] = "async"
        domain.config["event_processing"] = "async"
        domain.process(_place())
        assert _completed_handlers(caplog) == []

        Engine(domain=domain, test_mode=True).run()

        assert _completed_handlers(caplog) == SYNC_HANDLERS

    def test_a_subscriber_command_logs_its_line(self, domain, caplog):
        domain.config["message_processing"] = "async"
        domain.brokers["default"].publish("carts", {"order_id": "order-1"})

        Engine(domain=domain, test_mode=True).run()

        assert _completed_handlers(caplog) == SYNC_HANDLERS

    @pytest.mark.asyncio
    @pytest.mark.parametrize("command_cls", [PlaceOrder, RejectOrder])
    async def test_a_script_call_after_a_message_logs_nothing(
        self, domain, caplog, command_cls
    ):
        # One task runs both calls, so a marker left on would reach the second.
        domain.config["command_processing"] = "async"
        domain.process(command_cls(order_id="order-1"))
        [message] = domain.event_store.read("test::order:command")
        domain.config["command_processing"] = "sync"
        engine = Engine(domain=domain, test_mode=True)

        handled = await engine.handle_message(OrderCommandHandler, message)
        assert handled is (command_cls is PlaceOrder)
        caplog.clear()
        domain.process(_place("order-2"))

        assert _completed_handlers(caplog) == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("subscriber_cls", [CartSubscriber, RejectingSubscriber])
    async def test_a_script_call_after_a_broker_message_logs_nothing(
        self, domain, caplog, subscriber_cls
    ):
        engine = Engine(domain=domain, test_mode=True)

        handled = await engine.handle_broker_message(
            subscriber_cls, {"order_id": "order-1"}
        )
        assert handled is (subscriber_cls is CartSubscriber)
        caplog.clear()
        domain.process(_place("order-2"))

        assert _completed_handlers(caplog) == []


@pytest.mark.fastapi
class TestFastAPI:
    @pytest.fixture
    def client(self, domain):
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware, route_domain_map={"/orders": domain}
        )

        @app.post("/orders/async")
        async def place_async() -> None:
            current_domain.process(_place())

        # Starlette runs a plain ``def`` endpoint in a worker thread.
        @app.post("/orders/threadpool")
        def place_in_threadpool() -> None:
            current_domain.process(_place())

        @app.post("/unmapped")
        def place_in_own_context() -> None:
            with domain.domain_context():
                domain.process(_place())

        return TestClient(app)

    @pytest.mark.parametrize(
        "path", ["/orders/async", "/orders/threadpool", "/unmapped"]
    )
    def test_a_request_logs_one_line_per_handler(self, client, caplog, path):
        assert client.post(path).status_code == 200

        assert _completed_handlers(caplog) == SYNC_HANDLERS

    @pytest.mark.asyncio
    async def test_a_script_call_after_a_request_logs_nothing(self, domain, caplog):
        middleware = DomainContextMiddleware(
            FastAPI(), route_domain_map={"/orders": domain}
        )
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/orders",
                "headers": [],
                "query_string": b"",
                "server": ("testserver", 80),
                "scheme": "http",
            }
        )

        async def endpoint(_request: Request) -> Response:
            current_domain.process(_place())
            return Response()

        await middleware.dispatch(request, endpoint)
        assert _completed_handlers(caplog) == SYNC_HANDLERS
        caplog.clear()
        domain.process(_place("order-2"))

        assert _completed_handlers(caplog) == []


class TestValidation:
    @pytest.mark.parametrize("scope", ["sever", "", None, False, ["server"]])
    def test_init_refuses_an_unknown_scope(self, test_domain, scope):
        # pytest puts handlers on the root logger, so ``init()`` skips its
        # logging setup here and still checks the scope.
        assert logging.getLogger().handlers
        test_domain.config["logging"]["access"]["scope"] = scope

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            f"logging.access.scope must be 'always' or 'server', got {scope!r}"
        )

    @pytest.mark.parametrize("access", ["server", "", False, None, ["server"]])
    def test_init_refuses_an_access_value_that_is_not_a_table(
        self, test_domain, access
    ):
        test_domain.config["logging"]["access"] = access

        with pytest.raises(ConfigurationError, match="logging.access must be a table"):
            test_domain.init(traverse=False)

    @pytest.mark.parametrize("access", [{}, {"scope": "always"}, {"scope": "server"}])
    def test_init_accepts_the_two_scopes_and_an_empty_table(self, test_domain, access):
        test_domain.config["logging"]["access"] = access

        test_domain.init(traverse=False)

    def test_init_accepts_a_config_with_no_access_table(self, test_domain):
        del test_domain.config["logging"]["access"]

        test_domain.init(traverse=False)

    def test_check_reports_an_unknown_scope(self, test_domain):
        test_domain.config["logging"]["access"]["scope"] = "sever"

        errors = test_domain.check(traverse=False)["errors"]

        assert [e["message"] for e in errors] == [
            "logging.access.scope must be 'always' or 'server', got 'sever'"
        ]
