# --8<-- [start:errors]
from typing import ClassVar

import pytest

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Identifier
from protean.integrations.pytest import DomainFixture
from protean.server.engine import Engine

failures = Domain(name="failures", config={"event_processing": "async"})


class Shipment(Aggregate):
    order_id = Identifier(required=True)

    def dispatch(self):
        self.raise_(ShipmentDispatched(order_id=self.order_id))


class ShipmentDispatched(Event, part_of=Shipment):
    order_id = Identifier(required=True)


class FailingShipmentHandler(EventHandler, part_of=Shipment):
    """A handler that deliberately fails, for testing error classification."""

    errors_captured: ClassVar[list[dict]] = []

    @handle(ShipmentDispatched)
    def on_dispatched(self, event: ShipmentDispatched):
        raise ConnectionError("Database temporarily unavailable")

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        cls.errors_captured.append(
            {
                "exception": exc,
                "message_type": message.metadata.headers.type,
            }
        )


@pytest.fixture
def failures_ctx():
    for cls in (Shipment, ShipmentDispatched, FailingShipmentHandler):
        failures.register(cls)
    try:
        # The domain claims no folder, so it leaves the application's domain alone.
        failures.init(traverse=False)
        FailingShipmentHandler.errors_captured.clear()
        with DomainFixture(failures).domain_context():
            yield
    finally:
        failures.close()


@pytest.mark.usefixtures("failures_ctx")
class TestErrorHandling:
    """Level 3: Verify error classification and handle_error behavior."""

    def test_handle_error_receives_exception(self):
        """Verify that handle_error is called when a handler raises."""
        shipment = Shipment(order_id="ord-err-001")
        shipment.dispatch()
        failures.repository_for(Shipment).add(shipment)

        engine = Engine(failures, test_mode=True)
        engine.run()

        # The handler failed, but handle_error captured the exception
        assert len(FailingShipmentHandler.errors_captured) > 0
        captured = FailingShipmentHandler.errors_captured[0]
        assert isinstance(captured["exception"], ConnectionError)
        assert "temporarily unavailable" in str(captured["exception"])
        assert captured["message_type"] == "Failures.ShipmentDispatched.v1"


# --8<-- [end:errors]
