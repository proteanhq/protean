import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.port.broker import BrokerCapabilities
from protean.server import Engine
from protean.utils import fqn
from protean.utils.mixins import handle


class UserRegistered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()


class OrderPlaced(BaseEvent):
    id: Identifier()
    user_id: Identifier()
    amount: String()


class User(BaseAggregate):
    email: String()
    name: String()


class Order(BaseAggregate):
    user_id: Identifier()
    amount: String()


class UserSubscriber(BaseSubscriber):
    """Handles user registrations."""

    @handle(UserRegistered)
    def handle_user_registered(self, event: UserRegistered) -> None:
        pass


class OrderSubscriber(BaseSubscriber):
    """Handles placed orders."""

    @handle(OrderPlaced)
    def handle_order_placed(self, event: OrderPlaced) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Order)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(UserSubscriber, stream="user")
    test_domain.register(OrderSubscriber, stream="order")
    test_domain.init(traverse=False)


class TestConsumerGroupCreation:
    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_consumer_group_created_on_engine_initialization(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]

        consumer_groups = default_broker._consumer_groups()
        assert isinstance(consumer_groups, dict)

        assert len(consumer_groups) >= 2

        user_subscriber_fqn = fqn(UserSubscriber)
        order_subscriber_fqn = fqn(OrderSubscriber)

        assert user_subscriber_fqn in consumer_groups
        assert order_subscriber_fqn in consumer_groups

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_consumer_group_structure(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]
        info = default_broker._consumer_groups()

        user_subscriber_fqn = fqn(UserSubscriber)
        group_info = info[user_subscriber_fqn]

        assert group_info["name"] == user_subscriber_fqn
        assert "consumers" in group_info
        assert "created_at" in group_info
        assert "consumer_count" in group_info
        assert isinstance(group_info["consumers"], list)
        assert isinstance(group_info["consumer_count"], int)
        # No engine runs, so no consumer joins the group.
        assert group_info["consumer_count"] == 0

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_multiple_engines_create_same_groups(self, test_domain):
        Engine(test_domain, test_mode=True)
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]
        consumer_groups = default_broker._consumer_groups()
        user_subscriber_fqn = fqn(UserSubscriber)
        order_subscriber_fqn = fqn(OrderSubscriber)

        assert user_subscriber_fqn in consumer_groups
        assert order_subscriber_fqn in consumer_groups

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_consumer_group_names_use_subscriber_fqn(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]
        info = default_broker._consumer_groups()

        user_subscriber_fqn = fqn(UserSubscriber)
        order_subscriber_fqn = fqn(OrderSubscriber)

        assert user_subscriber_fqn in info
        assert order_subscriber_fqn in info

        assert "test_consumer_group_creation" in user_subscriber_fqn
        assert "UserSubscriber" in user_subscriber_fqn
        assert "test_consumer_group_creation" in order_subscriber_fqn
        assert "OrderSubscriber" in order_subscriber_fqn

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_consumer_groups_are_consistent_across_calls(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]

        info1 = default_broker._consumer_groups()
        info2 = default_broker._consumer_groups()

        assert info1 == info2

        user_subscriber_fqn = fqn(UserSubscriber)
        group1 = info1[user_subscriber_fqn]
        group2 = info2[user_subscriber_fqn]

        assert group1["created_at"] == group2["created_at"]
        assert group1["consumer_count"] == group2["consumer_count"]

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_create_group_is_idempotent(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]

        info_before = default_broker._consumer_groups()
        user_subscriber_fqn = fqn(UserSubscriber)
        created_at_before = info_before[user_subscriber_fqn]["created_at"]

        default_broker._create_group("user", user_subscriber_fqn)

        info_after = default_broker._consumer_groups()
        created_at_after = info_after[user_subscriber_fqn]["created_at"]

        assert created_at_before == created_at_after

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_different_subscribers_create_different_groups(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]
        info = default_broker._consumer_groups()

        user_subscriber_fqn = fqn(UserSubscriber)
        order_subscriber_fqn = fqn(OrderSubscriber)

        assert user_subscriber_fqn != order_subscriber_fqn
        assert user_subscriber_fqn in info
        assert order_subscriber_fqn in info

        user_group = info[user_subscriber_fqn]
        order_group = info[order_subscriber_fqn]

        assert "created_at" in user_group
        assert "created_at" in order_group

    @pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
    def test_data_reset_clears_consumer_groups(self, test_domain):
        Engine(test_domain, test_mode=True)

        default_broker = test_domain.brokers["default"]

        info_before = default_broker._consumer_groups()
        assert len(info_before) > 0

        default_broker.clear()

        info_after = default_broker._consumer_groups()
        assert len(info_after) == 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_consumer_groups_are_keyed_by_group_name(broker):
    broker._create_group("s", "g1")
    broker._create_group("s2", "g2")

    consumer_groups = broker._consumer_groups()

    assert set(consumer_groups) == {"g1", "g2"}
    for group_name, group_info in consumer_groups.items():
        assert group_info["name"] == group_name
        assert isinstance(group_info["consumer_count"], int)
        assert isinstance(group_info["pending"], int)
