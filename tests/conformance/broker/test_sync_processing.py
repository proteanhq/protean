import pytest

from protean import Subscriber
from protean.port.broker import BrokerCapabilities
from protean.utils import Processing

counter = 0


def count_up():
    global counter
    counter += 1


class DummySubscriber(Subscriber, stream="test_stream"):
    def __call__(self, data: dict):
        count_up()


@pytest.mark.requires(BrokerCapabilities.SUBSCRIBE)
def test_subscriber_sync_invocation(test_domain):
    global counter
    counter = 0

    test_domain.config["message_processing"] = Processing.SYNC.value

    test_domain.register(DummySubscriber)
    test_domain.init(traverse=False)

    stream = "test_stream"
    message = {"foo": "bar"}

    test_domain.brokers["default"].publish(stream, message)

    assert counter == 1
