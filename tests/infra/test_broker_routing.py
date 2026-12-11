import pytest

from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain


@pytest.mark.no_test_domain
class TestBrokerRouting:
    @pytest.fixture
    def multi_broker_domain(self):
        domain = Domain(name="MultiBrokerTest")
        domain.config["brokers"] = {
            "default": {"provider": "inline"},
            "secondary": {"provider": "inline"},
        }
        domain.config["command_processing"] = "sync"
        domain.config["event_processing"] = "sync"
        domain.config["message_processing"] = "sync"

        domain.init(traverse=False)

        with domain.domain_context():
            yield domain

    def test_specific_broker_publish_routes_to_that_broker_only(
        self, multi_broker_domain
    ):
        default_broker = multi_broker_domain.brokers["default"]
        secondary_broker = multi_broker_domain.brokers["secondary"]
        stream = "test_stream"
        message = {"key": "value_for_default"}

        with UnitOfWork():
            default_broker.publish(stream, message)

        result = default_broker.get_next(stream, "test_group")
        assert result is not None
        _, retrieved = result
        assert retrieved == message

        result = secondary_broker.get_next(stream, "test_group")
        assert result is None

    def test_secondary_broker_publish_routes_to_secondary_only(
        self, multi_broker_domain
    ):
        default_broker = multi_broker_domain.brokers["default"]
        secondary_broker = multi_broker_domain.brokers["secondary"]
        stream = "test_stream"
        message = {"key": "value_for_secondary"}

        with UnitOfWork():
            secondary_broker.publish(stream, message)

        result = default_broker.get_next(stream, "test_group")
        assert result is None

        result = secondary_broker.get_next(stream, "test_group")
        assert result is not None
        _, retrieved = result
        assert retrieved == message

    def test_different_messages_to_different_brokers(self, multi_broker_domain):
        default_broker = multi_broker_domain.brokers["default"]
        secondary_broker = multi_broker_domain.brokers["secondary"]
        stream = "test_stream"
        msg_default = {"target": "default"}
        msg_secondary = {"target": "secondary"}

        with UnitOfWork():
            default_broker.publish(stream, msg_default)
            secondary_broker.publish(stream, msg_secondary)

        result_default = default_broker.get_next(stream, "test_group")
        assert result_default is not None
        assert result_default[1] == msg_default

        result_secondary = secondary_broker.get_next(stream, "test_group")
        assert result_secondary is not None
        assert result_secondary[1] == msg_secondary

        assert default_broker.get_next(stream, "test_group") is None
        assert secondary_broker.get_next(stream, "test_group") is None

    def test_domain_brokers_publish_routes_to_default(self, multi_broker_domain):
        default_broker = multi_broker_domain.brokers["default"]
        secondary_broker = multi_broker_domain.brokers["secondary"]
        stream = "test_stream"
        message = {"via": "aggregator"}

        with UnitOfWork():
            multi_broker_domain.brokers.publish(stream, message)

        result = default_broker.get_next(stream, "test_group")
        assert result is not None
        assert result[1] == message

        assert secondary_broker.get_next(stream, "test_group") is None

    def test_publish_outside_uow_routes_to_specific_broker(self, multi_broker_domain):
        default_broker = multi_broker_domain.brokers["default"]
        secondary_broker = multi_broker_domain.brokers["secondary"]
        stream = "test_stream"

        secondary_broker.publish(stream, {"direct": "secondary"})

        assert secondary_broker.get_next(stream, "test_group") is not None
        assert default_broker.get_next(stream, "test_group") is None
