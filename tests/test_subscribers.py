import pytest

from protean import Subscriber
from protean.exceptions import NotSupportedError
from protean.utils import _fully_qualified_name


class NotifySSOSubscriber(Subscriber, stream="person_added"):
    """Tells an external SSO system about each new person."""

    def notify(self, data: dict):
        print("Received data: ", data)


class AnnotatedSubscriber(Subscriber, stream="person_added"):
    def special_method(self):
        pass


class TestSubscriberInitialization:
    def test_that_base_subscriber_class_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError):
            Subscriber()

    def test_that_subscriber_can_be_instantiated(self, test_domain):
        subscriber = NotifySSOSubscriber()
        assert subscriber is not None


class TestSubscriberRegistration:
    def test_that_domain_event_can_be_registered_with_domain(self, test_domain):
        test_domain.register(NotifySSOSubscriber)

        assert (
            _fully_qualified_name(NotifySSOSubscriber)
            in test_domain.registry.subscribers
        )

    def test_that_domain_event_can_be_registered_via_annotations(self, test_domain):
        """A subscriber that names its stream with the `stream` class keyword registers."""
        test_domain.register(AnnotatedSubscriber)

        assert (
            _fully_qualified_name(AnnotatedSubscriber)
            in test_domain.registry.subscribers
        )
