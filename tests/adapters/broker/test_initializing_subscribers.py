import pytest

from protean import Subscriber
from protean.exceptions import ConfigurationError


class DummySubscriber(Subscriber, stream="person_added"):
    def __call__(self, data: dict):
        print("Received data: ", data)


class DummySubscriberOnUnknownBroker(
    Subscriber, stream="person_added", broker="unknown"
):
    def __call__(self, data: dict):
        print("Received data: ", data)


def test_that_registered_subscribers_are_initialized(test_domain):
    test_domain.register(DummySubscriber)
    test_domain.init(traverse=False)

    assert "person_added" in test_domain.brokers["default"]._subscribers
    assert (
        DummySubscriber in test_domain.brokers["default"]._subscribers["person_added"]
    )


def test_that_subscribers_with_unknown_brokers_cannot_be_initialized(test_domain):
    test_domain.register(DummySubscriberOnUnknownBroker)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "Broker `unknown` has not been configured." in str(exc.value)
