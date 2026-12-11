import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils import Processing
from protean.utils.eventing import Message
from protean.utils.mixins import handle

error_handler_counter = 0


@pytest.fixture(autouse=True)
def reset_counters():
    global error_handler_counter
    error_handler_counter = 0


class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()


class User(BaseAggregate):
    email: String()
    name: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name


class ErrorHandlerEventHandler(BaseEventHandler):
    """Raises on every event."""

    @handle(Registered)
    def process_registered(self, event):
        raise Exception("Intentional test exception")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class ErrorHandlerSubscriber(BaseSubscriber):
    """Raises on every message."""

    def __call__(self, data):
        raise Exception("Intentional test exception")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


@pytest.fixture
def test_domain_setup(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value

    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(ErrorHandlerEventHandler, part_of=User)
    test_domain.register(ErrorHandlerSubscriber, stream="test_stream")

    test_domain.init(traverse=False)
    return test_domain


@pytest.mark.asyncio
async def test_handle_message_during_shutdown_still_runs(test_domain_setup):
    engine = Engine(domain=test_domain_setup, test_mode=True)

    user_id = "test-id-shutdown"
    user = User(id=user_id, email="shutdown@example.com", name="Shutdown Test")
    user.raise_(
        Registered(id=user_id, email="shutdown@example.com", name="Shutdown Test")
    )
    message = Message.from_domain_object(user._events[-1])

    # Shutdown stops a batch only by cancelling its task when drain_timeout
    # runs out. tests/server/test_shutdown_in_flight_batch.py covers that path.
    engine.shutting_down = True

    await engine.handle_message(ErrorHandlerEventHandler, message)
    assert error_handler_counter == 1

    await engine.handle_broker_message(ErrorHandlerSubscriber, {"data": "test"})
    assert error_handler_counter == 2


@pytest.mark.asyncio
async def test_handle_message_while_draining_still_runs(test_domain_setup):
    engine = Engine(domain=test_domain_setup, test_mode=True)
    engine.draining = True

    user_id = "test-id-draining"
    user = User(id=user_id, email="draining@example.com", name="Draining Test")
    user.raise_(
        Registered(id=user_id, email="draining@example.com", name="Draining Test")
    )
    message = Message.from_domain_object(user._events[-1])

    await engine.handle_message(ErrorHandlerEventHandler, message)
    assert error_handler_counter == 1

    # handle_broker_message likewise runs its subscriber while draining.
    await engine.handle_broker_message(ErrorHandlerSubscriber, {"data": "test"})
    assert error_handler_counter == 2
