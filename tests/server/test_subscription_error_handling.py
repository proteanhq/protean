import pytest

from protean import Aggregate, Event, EventHandler, Subscriber, apply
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


class Registered(Event, part_of="User"):
    id: Identifier()
    email: String()
    name: String()


class User(Aggregate, event_sourced=True):
    email: String()
    name: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class ErrorHandlerEventHandler(EventHandler, part_of=User):
    """Raises on every event."""

    @handle(Registered)
    def process_registered(self, event):
        raise Exception("Intentional test exception")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class ErrorHandlerSubscriber(Subscriber, stream="test_stream"):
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

    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(ErrorHandlerEventHandler)
    test_domain.register(ErrorHandlerSubscriber)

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
