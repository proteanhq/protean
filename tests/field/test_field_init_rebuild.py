from enum import Enum
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    ProcessManager,
    Projection,
    ValueObject,
    apply,
)
from protean.core.value_object import value_object_from_entity
from protean.fields import HasMany, field
from protean.fields import ValueObject as ValueObjectField
from protean.testing import given
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


def make_ref() -> str:
    return str(uuid4())


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Address(ValueObject):
    street: str = field(default="", min_length=0)
    ref: str = field(default_factory=make_ref, init=False)


class LineItem(Entity):
    sku: str = field(default="", min_length=0)
    checked: bool = field(default=False, init=False)

    def check(self) -> None:
        self.checked = True


class Order(Aggregate, fact_events=True):
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)
    address = ValueObjectField(Address)
    items = HasMany(LineItem)

    def place(self) -> None:
        self.status = OrderStatus.PLACED
        self.raise_(OrderPlaced(order_id=self.id))


class OrderPlaced(Event):
    order_id: str | None = None
    ref: str = field(default_factory=make_ref, init=False)


class PlaceOrder(Command):
    order_id: str | None = None
    ref: str = field(default_factory=make_ref, init=False)


class ShipOrder(Command):
    order_id: str = field(identifier=True, max_length=50)
    address: Address | None = None


received_refs: list[str] = []


class OrderCommandHandler(CommandHandler):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        received_refs.append(command.ref)

    @handle(ShipOrder)
    def ship(self, command: ShipOrder) -> None:
        pass


class AccountOpened(Event):
    account_id: str | None = None
    holder: str | None = None
    address: Address | None = None
    ref: str = field(default_factory=make_ref, init=False)


class AccountFrozen(Event):
    account_id: str | None = None


class FreezeAccount(Command):
    account_id: str | None = None


class Account(Aggregate, event_sourced=True, fact_events=True):
    holder: str | None = None
    status: str = field(default="OPEN", init=False)
    address = ValueObjectField(Address)

    @classmethod
    def open(cls, holder: str, address: Address) -> "Account":
        account = cls(holder=holder, address=address)
        account.raise_(
            AccountOpened(account_id=account.id, holder=holder, address=address)
        )
        return account

    def freeze(self) -> None:
        self.raise_(AccountFrozen(account_id=self.id))

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.id = event.account_id
        self.holder = event.holder
        self.address = event.address

    @apply
    def frozen(self, event: AccountFrozen) -> None:
        self.status = "FROZEN"


class AccountCommandHandler(CommandHandler):
    @handle(FreezeAccount)
    def freeze(self, command: FreezeAccount) -> None:
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.freeze()
        repo.add(account)


class OrderShipped(Event):
    order_id: str | None = None


class Shipping(ProcessManager, stream_categories=["test::order"]):
    order_id: str = field(identifier=True, max_length=50)
    address: Address | None = None
    stage: str = field(default="NEW", init=False)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None:
        self.address = Address(street="Main")
        self.stage = "PLACED"
        started_shipping.append(self.address.ref)

    @handle(OrderShipped, correlate="order_id")
    def shipped(self, event: OrderShipped) -> None:
        loaded_shipping.append((self.stage, self.address.ref))


started_shipping: list[str] = []
loaded_shipping: list[tuple[str, str]] = []


class OrderSummary(Projection, cache="default"):
    order_id: str = field(identifier=True, max_length=50)
    ref: str = field(default_factory=make_ref, init=False)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    received_refs.clear()
    started_shipping.clear()
    loaded_shipping.clear()
    test_domain.register(Address)
    test_domain.register(Order)
    test_domain.register(LineItem, part_of=Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(ShipOrder, part_of=Order)
    test_domain.register(OrderCommandHandler, part_of=Order)
    test_domain.register(Account)
    test_domain.register(AccountOpened, part_of=Account)
    test_domain.register(AccountFrozen, part_of=Account)
    test_domain.register(FreezeAccount, part_of=Account)
    test_domain.register(AccountCommandHandler, part_of=Account)
    test_domain.register(OrderSummary)
    test_domain.register(OrderShipped, part_of=Order)
    test_domain.register(Shipping)
    test_domain.init(traverse=False)


def placed_order() -> Order:
    order = Order(address=Address(street="Main"), items=[LineItem(sku="A")])
    order.items[0].check()
    order.place()
    return order


def frozen_account(test_domain, address: Address) -> Account:
    account = Account.open("Jane", address)
    account.freeze()
    test_domain.repository_for(Account).add(account)
    return account


class TestRepositoryLoad:
    def test_the_loaded_aggregate_holds_the_stored_value(self, test_domain):
        order = placed_order()
        test_domain.repository_for(Order).add(order)

        loaded = test_domain.repository_for(Order).get(order.id)

        assert loaded.status == OrderStatus.PLACED
        assert not loaded.state_.is_changed

    def test_the_loaded_value_object_and_child_entity_hold_their_values(
        self, test_domain
    ):
        order = placed_order()
        test_domain.repository_for(Order).add(order)

        loaded = test_domain.repository_for(Order).get(order.id)

        assert loaded.address.ref == order.address.ref
        assert len(loaded.items) == 1
        assert loaded.items[0].checked is True


class TestSnapshotLoad:
    def _write_snapshot_with_status(self, test_domain, account, status):
        adapter = test_domain.event_store._adapter
        stream = f"{Account.meta_.stream_category}:snapshot-{account.id}"
        test_domain.create_snapshot(Account, account.id)
        snapshot = adapter.get_last_stream_message(stream)
        assert snapshot["data"]["status"] == "FROZEN"
        adapter.write_message(
            stream, "SNAPSHOT", {**snapshot["data"], "status": status}
        )

    def test_the_latest_load_takes_the_value_from_the_snapshot(self, test_domain):
        address = Address(street="Main")
        account = frozen_account(test_domain, address)
        self._write_snapshot_with_status(test_domain, account, "FROM-SNAPSHOT")

        loaded = test_domain.repository_for(Account).get(account.id)

        assert loaded.status == "FROM-SNAPSHOT"
        assert loaded.address.ref == address.ref

    def test_a_past_version_load_takes_the_value_from_the_snapshot(self, test_domain):
        account = frozen_account(test_domain, Address(street="Main"))
        self._write_snapshot_with_status(test_domain, account, "FROM-SNAPSHOT")

        loaded = test_domain.repository_for(Account).get(account.id, at_version=1)

        assert loaded.status == "FROM-SNAPSHOT"


class TestFactEvents:
    def _last_fact_event(self, test_domain, aggregate):
        stream = f"{type(aggregate).meta_.stream_category}-fact-{aggregate.id}"
        messages = test_domain.event_store.read(stream)
        assert len(messages) > 0, "Expected a fact event but got none"
        return messages[-1].to_domain_object()

    def test_the_fact_event_carries_the_aggregate_values(self, test_domain):
        order = placed_order()
        test_domain.repository_for(Order).add(order)

        fact_event = self._last_fact_event(test_domain, order)

        assert fact_event.status == OrderStatus.PLACED
        assert fact_event.address.ref == order.address.ref
        assert fact_event.items[0].checked is True

    def test_an_event_sourced_fact_event_carries_the_values(self, test_domain):
        address = Address(street="Main")
        account = frozen_account(test_domain, address)

        fact_event = self._last_fact_event(test_domain, account)

        assert fact_event.status == "FROZEN"
        assert fact_event.address.ref == address.ref

    def test_the_fact_event_constructor_takes_an_init_false_aggregate_field(self):
        fact_event = Order._fact_event_cls(status=OrderStatus.PLACED)

        assert fact_event.status == OrderStatus.PLACED


class TestEventsAndCommands:
    def test_a_raised_event_keeps_the_value_through_save_and_read(self, test_domain):
        order = Order(address=Address(street="Main"))
        event = OrderPlaced(order_id=order.id)
        raised_ref = event.ref
        order.raise_(event)
        test_domain.repository_for(Order).add(order)

        messages = test_domain.event_store.read(
            f"{Order.meta_.stream_category}-{order.id}"
        )
        assert len(messages) > 0, "Expected the raised event but got none"
        stored = messages[0].to_domain_object()

        assert stored.ref == raised_ref

    def test_an_event_with_an_embedded_value_object_reads_back(self, test_domain):
        address = Address(street="Main")
        account = frozen_account(test_domain, address)

        messages = test_domain.event_store.read(
            f"{Account.meta_.stream_category}-{account.id}"
        )
        assert len(messages) > 0, "Expected the raised events but got none"
        opened = messages[0].to_domain_object()

        assert opened.address.ref == address.ref

    def test_the_enriched_command_keeps_the_value(self, test_domain):
        test_domain.register_command_enricher(lambda command: {"source": "test"})
        command = PlaceOrder(order_id="1")

        test_domain.process(command, asynchronous=False)

        assert received_refs == [command.ref]

    def test_a_stored_command_with_an_embedded_value_object_reads_back(
        self, test_domain
    ):
        command = ShipOrder(order_id="1", address=Address(street="Main"))
        test_domain.process(command, asynchronous=False)

        stored = test_domain.event_store.read_last_message(
            f"{Order.meta_.stream_category}:command-1"
        )
        assert stored is not None, "Expected the stored command but got none"

        assert stored.to_domain_object().address.ref == command.address.ref

    def test_seeded_events_keep_the_value(self, test_domain):
        account_id = str(uuid4())
        opened = AccountOpened(
            account_id=account_id, holder="Jane", address=Address(street="Main")
        )

        given(Account, opened).process(FreezeAccount(account_id=account_id))

        messages = test_domain.event_store.read(
            f"{Account.meta_.stream_category}-{account_id}"
        )
        assert len(messages) > 0, "Expected the seeded event but got none"
        assert messages[0].to_domain_object().ref == opened.ref


class TestProjectionCache:
    def test_get_returns_the_stored_value(self, test_domain):
        cache = test_domain.cache_for(OrderSummary)
        summary = OrderSummary(order_id="1")
        cache.add(summary)

        cached = cache.get(cache.key_for(OrderSummary, "1"))

        assert cached.ref == summary.ref

    def test_get_all_returns_the_stored_values(self, test_domain):
        cache = test_domain.cache_for(OrderSummary)
        summary = OrderSummary(order_id="1")
        cache.add(summary)

        cached = cache._get_all(cache.pattern_for(OrderSummary))

        assert [c.ref for c in cached] == [summary.ref]


class TestProcessManagerLoad:
    def test_a_reloaded_process_manager_keeps_its_value_object_values(
        self, test_domain
    ):
        order_id = str(uuid4())
        Shipping._handle(OrderPlaced(order_id=order_id))
        assert len(started_shipping) == 1, "Expected the start handler to run"

        Shipping._handle(OrderShipped(order_id=order_id))

        assert loaded_shipping == [("PLACED", started_shipping[0])]


class TestFromValueObject:
    def test_the_entity_takes_the_init_false_value_from_the_value_object(self):
        line_item_vo_cls = value_object_from_entity(LineItem)
        line_item_vo = line_item_vo_cls(sku="A", checked=True)

        line_item = LineItem.from_value_object(line_item_vo)

        assert line_item.sku == "A"
        assert line_item.checked is True
