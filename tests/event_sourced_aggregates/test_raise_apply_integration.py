# `@apply` handlers are the single source of truth for state changes, so
# `raise_()` runs them.

from enum import Enum
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, HasMany, Identifier, Reference, String
from protean.fields import ValueObject as ValueObjectField


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class UserRegistered(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(max_length=50, required=True)
    email: String(required=True)


class UserActivated(Event, part_of="User"):
    user_id: Identifier(required=True)


class UserRenamed(Event, part_of="User"):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class User(Aggregate, event_sourced=True):
    user_id: Identifier(identifier=True)
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=UserStatus)

    @classmethod
    def register(cls, user_id, name, email):
        user = cls._create_new(user_id=user_id)
        user.raise_(UserRegistered(user_id=user_id, name=name, email=email))
        return user

    def activate(self):
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name):
        self.raise_(UserRenamed(user_id=self.user_id, name=name))

    @apply
    def registered(self, event: UserRegistered):
        self.user_id = event.user_id
        self.name = event.name
        self.email = event.email
        self.status = UserStatus.INACTIVE.value

    @apply
    def activated(self, event: UserActivated):
        self.status = UserStatus.ACTIVE.value

    @apply
    def renamed(self, event: UserRenamed):
        self.name = event.name


class AccountOpened(Event, part_of="Account"):
    account_number: String(required=True)
    holder_name: String(required=True)
    initial_balance: Float(required=True)


class DepositMade(Event, part_of="Account"):
    account_number: String(required=True)
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    account_number: String(identifier=True)
    holder_name: String(required=True)
    balance: Float(default=0.0)

    @classmethod
    def open(cls, account_number, holder_name, initial_balance):
        account = cls._create_new(account_number=account_number)
        account.raise_(
            AccountOpened(
                account_number=account_number,
                holder_name=holder_name,
                initial_balance=initial_balance,
            )
        )
        return account

    def deposit(self, amount):
        self.raise_(DepositMade(account_number=self.account_number, amount=amount))

    @apply
    def on_opened(self, event: AccountOpened):
        self.account_number = event.account_number
        self.holder_name = event.holder_name
        self.balance = event.initial_balance

    @apply
    def on_deposit(self, event: DepositMade):
        self.balance = (self.balance or 0.0) + event.amount


class Address(ValueObject):
    street: String(max_length=100)
    city: String(max_length=50)


class PersonCreated(Event, part_of="Person"):
    person_id: Identifier(required=True)
    name: String(required=True)
    street: String()
    city: String()


class Person(Aggregate, event_sourced=True):
    person_id: Identifier(identifier=True)
    name: String(required=True)
    address: ValueObjectField(Address)

    @classmethod
    def create(cls, person_id, name, street=None, city=None):
        person = cls._create_new(person_id=person_id)
        person.raise_(
            PersonCreated(person_id=person_id, name=name, street=street, city=city)
        )
        return person

    @apply
    def on_created(self, event: PersonCreated):
        self.person_id = event.person_id
        self.name = event.name
        if event.street and event.city:
            self.address = Address(street=event.street, city=event.city)


class LineItem(Entity, part_of="Order"):
    product_name: String(max_length=100)
    quantity: Float(default=1.0)


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer: String(required=True)


class ItemAdded(Event, part_of="Order"):
    order_id: Identifier(required=True)
    product_name: String(required=True)
    quantity: Float(required=True)


class Order(Aggregate, event_sourced=True):
    order_id: Identifier(identifier=True)
    customer: String(required=True)
    items: HasMany(LineItem)

    @classmethod
    def place(cls, order_id, customer):
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderPlaced(order_id=order_id, customer=customer))
        return order

    def add_item(self, product_name, quantity):
        self.raise_(
            ItemAdded(
                order_id=self.order_id,
                product_name=product_name,
                quantity=quantity,
            )
        )

    @apply
    def on_placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.customer = event.customer

    @apply
    def on_item_added(self, event: ItemAdded):
        self.add_items(
            LineItem(product_name=event.product_name, quantity=event.quantity)
        )


class ItemCreated(Event, part_of="Item"):
    item_id: Identifier(required=True)
    name: String(required=True)


class Item(Aggregate, event_sourced=True):
    item_id: Identifier(identifier=True)
    name: String(required=True)
    audit_log: String(default="")

    @apply
    def on_created_set_fields(self, event: ItemCreated):
        self.item_id = event.item_id
        self.name = event.name

    @apply
    def on_created_set_audit(self, event: ItemCreated):
        self.audit_log = f"created:{event.name}"


class Team(Aggregate):
    name: String()


class PlayerSigned(Event, part_of="Player"):
    player_id: Identifier(required=True)
    name: String(required=True)


class Player(Aggregate, event_sourced=True):
    player_id: Identifier(identifier=True)
    name: String()
    team = Reference("Team")

    @apply
    def signed(self, event: PlayerSigned):
        self.player_id = event.player_id
        self.name = event.name


class Simple(Aggregate):
    msg: String()


class SimpleEvent(Event, part_of=Simple):
    msg: String()


class Orphan(Aggregate, event_sourced=True):
    data: String()


class OrphanEvent(Event, part_of=Orphan):
    data: String()


class Opened(Event, part_of="ReplayedOrphan"):
    data: String()


class ReplayedOrphan(Aggregate, event_sourced=True):
    data: String()

    @apply
    def opened(self, event: Opened) -> None:
        self.data = event.data


class ReplayedOrphanEvent(Event, part_of=ReplayedOrphan):
    data: String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserRegistered)
    test_domain.register(UserActivated)
    test_domain.register(UserRenamed)
    test_domain.register(Account)
    test_domain.register(AccountOpened)
    test_domain.register(DepositMade)
    test_domain.register(Item)
    test_domain.register(ItemCreated)
    test_domain.register(Person)
    test_domain.register(PersonCreated)
    test_domain.register(Order)
    test_domain.register(LineItem)
    test_domain.register(OrderPlaced)
    test_domain.register(ItemAdded)
    test_domain.register(Team)
    test_domain.register(Player)
    test_domain.register(PlayerSigned)
    test_domain.init(traverse=False)


class TestRaiseAppliesState:
    def test_raise_applies_state_immediately(self):
        user = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        assert user.name == "John"
        assert user.email == "j@example.com"
        assert user.status == UserStatus.INACTIVE.value

    def test_raise_applies_subsequent_events(self):
        user = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        user.activate()
        assert user.status == UserStatus.ACTIVE.value

        user.change_name("Jane")
        assert user.name == "Jane"

    def test_create_new_produces_valid_aggregate(self):
        uid = str(uuid4())
        user = User._create_new(user_id=uid)
        assert user.user_id == uid
        # `_create_new()` applies no event.
        assert user.name is None


class TestLiveReplayEquivalence:
    def test_live_and_replay_produce_identical_state(self):
        live = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        live.activate()
        live.change_name("Jane")

        replayed = User.from_events(live._events)

        assert replayed.user_id == live.user_id
        assert replayed.name == live.name
        assert replayed.email == live.email
        assert replayed.status == live.status
        assert replayed._version == live._version

    def test_equivalence_with_single_event(self):
        live = User.register(
            user_id=str(uuid4()), name="Alice", email="alice@example.com"
        )

        replayed = User.from_events(live._events)

        assert replayed.user_id == live.user_id
        assert replayed.name == live.name
        assert replayed.status == live.status


class TestFromEventsDecoupled:
    def test_from_events_does_not_require_matching_constructor(self):
        # `from_events()` bypasses the constructor, so the first event's fields
        # need not match it.
        account = Account.open("ACC-001", "Alice", 1000.0)

        replayed = Account.from_events(account._events)

        assert replayed.account_number == "ACC-001"
        assert replayed.holder_name == "Alice"
        assert replayed.balance == 1000.0

    def test_from_events_handles_multiple_events(self):
        account = Account.open("ACC-002", "Bob", 500.0)
        account.deposit(250.0)
        account.deposit(100.0)

        replayed = Account.from_events(account._events)

        assert replayed.balance == 850.0
        # Three events give versions 0, 1 and 2.
        assert replayed._version == 2


class TestVersionPerEvent:
    def test_version_increments_once_per_event_not_per_projection(self):
        # `Item` has two `@apply` handlers for `ItemCreated`. One event still
        # gives version 0.
        item_id = str(uuid4())
        event = ItemCreated(item_id=item_id, name="Widget")

        item = Item.from_events([event])

        assert item.name == "Widget"
        assert item.audit_log == "created:Widget"
        assert item._version == 0

    def test_version_correct_after_raise(self):
        item = Item._create_new(item_id=str(uuid4()))
        item.raise_(ItemCreated(item_id=str(item.item_id), name="Gadget"))

        assert item._version == 0

    def test_version_correct_through_multiple_events(self):
        user = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        assert user._version == 0

        user.activate()
        assert user._version == 1

        user.change_name("Jane")
        assert user._version == 2

        replayed = User.from_events(user._events)
        assert replayed._version == 2


class TestEventStoreRoundTrip:
    @pytest.mark.eventstore
    def test_create_persist_reload_produces_identical_state(self, test_domain):
        user = User.register(user_id=str(uuid4()), name="John", email="j@example.com")
        user.activate()
        user.change_name("Jane")

        test_domain.repository_for(User).add(user)

        loaded = test_domain.repository_for(User).get(user.user_id)

        assert loaded.user_id == user.user_id
        assert loaded.name == user.name
        assert loaded.email == user.email
        assert loaded.status == user.status
        assert loaded._version == user._version


class TestCreateNewAutoIdentity:
    def test_auto_generates_identity_when_not_provided(self):
        user = User._create_new()
        assert user.user_id is not None
        assert isinstance(user.user_id, str)
        assert len(user.user_id) > 0

    def test_auto_identity_is_unique_each_call(self):
        u1 = User._create_new()
        u2 = User._create_new()
        assert u1.user_id != u2.user_id

    def test_auto_identity_can_raise_events(self):
        user = User._create_new()
        uid = user.user_id
        user.raise_(UserRegistered(user_id=uid, name="Auto", email="auto@test.com"))
        assert user.name == "Auto"
        assert user.user_id == uid


class TestReconstitutionWithValueObject:
    def test_create_for_reconstitution_initializes_vo_shadow_fields(self):
        person = Person._create_for_reconstitution()

        assert person.address is None
        assert person.__dict__["address_street"] is None
        assert person.__dict__["address_city"] is None

    def test_from_events_with_value_object(self):
        person = Person.create("P-001", "Alice", street="123 Main", city="Springfield")

        replayed = Person.from_events(person._events)
        assert replayed.person_id == "P-001"
        assert replayed.name == "Alice"
        assert replayed.address is not None
        assert replayed.address.street == "123 Main"
        assert replayed.address.city == "Springfield"

    def test_from_events_with_none_value_object(self):
        person = Person.create("P-002", "Bob")

        replayed = Person.from_events(person._events)
        assert replayed.name == "Bob"
        assert replayed.address is None


class TestReconstitutionWithHasMany:
    def test_create_for_reconstitution_sets_up_association_methods(self):
        order = Order._create_for_reconstitution()
        assert hasattr(order, "add_items")
        assert hasattr(order, "remove_items")
        assert hasattr(order, "get_one_from_items")
        assert hasattr(order, "filter_items")

    def test_raise_with_has_many_child_entities(self):
        order = Order.place("ORD-001", "Alice")
        order.add_item("Widget", 3.0)
        order.add_item("Gadget", 1.0)

        assert order.customer == "Alice"
        assert len(order.items) == 2
        assert order.items[0].product_name == "Widget"
        assert order.items[1].product_name == "Gadget"

    def test_from_events_with_has_many(self):
        order = Order.place("ORD-002", "Bob")
        order.add_item("Widget", 2.0)

        replayed = Order.from_events(order._events)
        assert replayed.customer == "Bob"
        assert len(replayed.items) == 1
        assert replayed.items[0].product_name == "Widget"
        assert replayed.items[0].quantity == 2.0


class TestReconstitutionWithReference:
    def test_create_for_reconstitution_initializes_reference_shadow_field(self):
        player = Player._create_for_reconstitution()
        assert "team_id" in player.__dict__
        assert player.__dict__["team_id"] is None

    def test_from_events_with_reference(self):
        signed = PlayerSigned(player_id="PL-1", name="Ada")

        replayed = Player.from_events([signed])
        assert replayed.player_id == "PL-1"
        assert replayed.name == "Ada"
        assert replayed.team_id is None


class TestBackwardCompatibility:
    def test_dual_mutation_pattern_still_works(self):
        # The `@apply` handler overwrites the direct change with the same value.
        uid = str(uuid4())
        user = User(user_id=uid, name="Initial", email="init@test.com")
        user.name = "Direct"
        user.raise_(UserRenamed(user_id=uid, name="Direct"))

        assert user.name == "Direct"

    def test_non_es_aggregate_unaffected(self, test_domain):
        # On an aggregate that is not event-sourced, `raise_()` runs no `@apply`
        # handler.
        test_domain.register(Simple)
        test_domain.register(SimpleEvent)
        test_domain.init(traverse=False)

        s = Simple(msg="hello")
        s.raise_(SimpleEvent(msg="world"))

        assert s.msg == "hello"
        assert len(s._events) == 1


class TestMissingApplyHandler:
    def test_event_without_apply_handler_warns_at_init(self, test_domain, caplog):
        import logging

        test_domain.register(Orphan)
        test_domain.register(OrphanEvent)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert any(
            "OrphanEvent" in r.message and "@apply handler" in r.message
            for r in caplog.records
        )

    def test_raise_without_handler_raises_runtime_error(self, test_domain):
        test_domain.register(Orphan)
        test_domain.register(OrphanEvent)
        test_domain.init(traverse=False)

        orphan = Orphan(data="test")
        with pytest.raises(IncorrectUsageError, match="No @apply handler registered"):
            orphan.raise_(OrphanEvent(data="boom"))

    def test_replay_without_handler_raises_incorrect_usage_error(self, test_domain):
        test_domain.register(ReplayedOrphan)
        test_domain.register(Opened)
        test_domain.register(ReplayedOrphanEvent)
        test_domain.init(traverse=False)

        with pytest.raises(
            IncorrectUsageError, match="No @apply handler registered for event"
        ):
            ReplayedOrphan.from_events(
                [Opened(data="first"), ReplayedOrphanEvent(data="boom")]
            )


class MemberJoined(Event, part_of="Member"):
    member_id: Identifier(required=True)
    name: String(required=True)


# Names of the event classes `Member._apply_handler` received, in order.
member_applied_event_types: list[str] = []


class Member(Aggregate, event_sourced=True, fact_events=True):
    member_id: Identifier(identifier=True)
    name: String(required=True)

    def _apply_handler(self, event):
        member_applied_event_types.append(type(event).__name__)
        super()._apply_handler(event)

    @classmethod
    def join(cls, member_id, name):
        member = cls._create_new(member_id=member_id)
        member.raise_(MemberJoined(member_id=member_id, name=name))
        return member

    @apply
    def joined(self, event: MemberJoined):
        self.member_id = event.member_id
        self.name = event.name


class TestFactEventExclusion:
    @pytest.fixture(autouse=True)
    def register_member(self, test_domain):
        test_domain.register(Member)
        test_domain.register(MemberJoined)
        test_domain.init(traverse=False)
        member_applied_event_types.clear()

    def test_fact_events_do_not_trigger_apply(self, test_domain):
        """`repository.add()` raises a fact event through `raise_`, which skips `@apply` for fact events.

        `Member` records each event its `_apply_handler` receives, and has no
        `@apply` handler for its fact event, so running one would also raise
        `IncorrectUsageError`.
        """
        member = Member.join(member_id=str(uuid4()), name="John")
        test_domain.repository_for(Member).add(member)

        category = Member.meta_.stream_category
        facts = test_domain.event_store.read(f"{category}-fact-{member.member_id}")
        assert len(facts) == 1
        assert facts[0].metadata.headers.type.endswith("MemberFactEvent.v1")
        assert member.name == "John"
        assert member_applied_event_types == ["MemberJoined"]
