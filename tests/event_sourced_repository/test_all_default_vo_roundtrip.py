from uuid import uuid4

import pytest

from protean import Aggregate, Event, ValueObject
from protean.core.aggregate import apply
from protean.domain import Domain
from protean.fields import Identifier, Integer
from protean.fields import ValueObject as ValueObjectField
from tests.shared import MESSAGE_DB_URI


class StockLevels(ValueObject):
    on_hand = Integer(default=0)
    reserved = Integer(default=0)
    available = Integer(default=0)


class StockInitialized(Event, part_of="InventoryItem"):
    item_id = Identifier(required=True)
    initial_quantity = Integer(required=True)


class InventoryItem(Aggregate, event_sourced=True):
    item_id = Identifier(identifier=True)
    levels = ValueObjectField(StockLevels)

    @classmethod
    def initialize(cls, item_id, initial_quantity):
        item = cls(item_id=item_id)
        item.raise_(
            StockInitialized(item_id=item_id, initial_quantity=initial_quantity)
        )
        return item

    @apply
    def on_initialized(self, event: StockInitialized):
        self.item_id = event.item_id
        self.levels = StockLevels(
            on_hand=event.initial_quantity,
            reserved=0,
            available=event.initial_quantity,
        )


def _round_trip(domain, initial_quantity):
    item = InventoryItem.initialize(
        item_id=str(uuid4()), initial_quantity=initial_quantity
    )
    domain.repository_for(InventoryItem).add(item)
    return domain.repository_for(InventoryItem).get(item.item_id)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    # ``no_test_domain`` classes (the Message-DB variant) get ``None`` here and
    # build their own domain.
    if test_domain is None:
        return
    test_domain.register(InventoryItem)
    test_domain.register(StockInitialized)
    test_domain.init(traverse=False)


class TestAllDefaultValueObjectRoundTrip:
    def test_all_default_vo_reloads_as_equal_vo(self, test_domain):
        """Replay keeps a value object whose fields all hold falsy defaults (#1078)."""
        # With an initial quantity of 0, every `StockLevels` field holds its
        # default of 0.
        reloaded = _round_trip(test_domain, initial_quantity=0)

        assert reloaded.levels is not None
        assert reloaded.levels == StockLevels(on_hand=0, reserved=0, available=0)

    def test_non_default_vo_reloads_as_equal_vo(self, test_domain):
        # Control case: a value object with a non-default field.
        reloaded = _round_trip(test_domain, initial_quantity=5)

        assert reloaded.levels == StockLevels(on_hand=5, reserved=0, available=5)


def _make_messagedb_domain():
    domain = Domain(name="InventoryMDB")
    domain.config["event_store"] = {
        "provider": "message_db",
        "database_uri": MESSAGE_DB_URI,
    }
    domain.register(InventoryItem)
    domain.register(StockInitialized)
    domain.init(traverse=False)
    return domain


@pytest.mark.message_db
@pytest.mark.no_test_domain
class TestAllDefaultValueObjectRoundTripOnMessageDB:
    @pytest.fixture
    def domain(self):
        # The autouse ``_isolate_message_db`` fixture gives this test a clean
        # store. ``no_test_domain`` makes ``test_domain`` yield ``None``, so
        # ``run_around_tests`` does nothing. Closing the domain here closes the
        # store, which avoids a connection-pool leak, and releases its classes.
        domain = _make_messagedb_domain()
        try:
            with domain.domain_context():
                yield domain
        finally:
            domain.close()

    def test_all_default_vo_reloads_as_equal_vo(self, domain):
        reloaded = _round_trip(domain, initial_quantity=0)

        assert reloaded.levels is not None
        assert reloaded.levels == StockLevels(on_hand=0, reserved=0, available=0)
