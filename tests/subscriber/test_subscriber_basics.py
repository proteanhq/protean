import pytest

from protean import Subscriber
from protean.exceptions import IncorrectUsageError, NotSupportedError


class BadSubscriber(Subscriber, stream=None):
    def __call__(self, payload: dict) -> None:
        pass


class NoBrokerSubscriber(Subscriber, stream="some_stream", broker=None):
    def __call__(self, payload: dict) -> None:
        pass


class TestSubscriberEdgeCases:
    def test_base_subscriber_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError, match="cannot be instantiated"):
            Subscriber()

    def test_subscriber_without_stream_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="associated with a stream"):
            test_domain.register(BadSubscriber)
            test_domain.init(traverse=False)

    def test_subscriber_without_broker_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="associated with a Broker"):
            test_domain.register(NoBrokerSubscriber)
            test_domain.init(traverse=False)
