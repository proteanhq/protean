import copy
import pickle
from contextlib import nullcontext
from enum import Enum
from itertools import count
from typing import Any

import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import atomic_change
from protean.core.entity import invariant
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields import field
from protean.fields.association import _Reference
from protean.utils.globals import current_domain


class Money(ValueObject):
    amount: float | None = None
    currency: str | None = field(max_length=3, default=None)


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)
    balance: float = 0.0
    nickname: str | None = field(max_length=50, default=None)
    limit: Money | None = None

    @invariant.pre
    def name_must_not_be_frozen(self):
        if self.name == "frozen":
            raise ValidationError({"_entity": ["Account is frozen"]})

    @invariant.post
    def balance_must_not_be_negative(self):
        if self.balance is not None and self.balance < 0:
            raise ValidationError({"balance": ["Balance cannot be negative"]})

    @invariant.post
    def nickname_must_not_be_reserved(self):
        if self.nickname == "admin":
            raise ValidationError({"nickname": ["Nickname is reserved"]})

    @invariant.post
    def limit_must_not_be_negative(self):
        if self.limit is not None and self.limit.amount < 0:
            raise ValidationError({"limit": ["Limit cannot be negative"]})

    def withdraw(self, amount: float) -> None:
        self.balance -= amount

    def rename_and_withdraw(self, name: str, amount: float) -> None:
        self.name = name
        self.balance -= amount


class AccountRenamed(Event, part_of=Account):
    name: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    total: float = 0.0
    items: list["OrderItem"] = field(default_factory=list)
    note: "OrderNote | None" = None

    @invariant.post
    def total_must_match_items(self):
        if self.total != sum(item.quantity * item.price for item in self.items):
            raise ValidationError({"_entity": ["Total must match the items"]})

    @invariant.post
    def note_must_not_be_blank(self):
        if self.note is not None and self.note.text == "":
            raise ValidationError({"_entity": ["Note cannot be blank"]})


class OrderItem(Entity, part_of=Order):
    quantity: int | None = None
    price: float | None = None


class OrderNote(Entity, part_of=Order):
    text: str | None = field(max_length=100, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Invoice(Aggregate):
    amount: float | None = None
    customer = _Reference(Customer)

    @invariant.post
    def blocked_customer_cannot_be_billed(self):
        if self.customer is not None and self.customer.name == "blocked":
            raise ValidationError({"customer": ["Customer is blocked"]})

    @invariant.post
    def large_invoice_needs_a_customer(self):
        if self.amount is not None and self.amount > 100 and self.customer is None:
            raise ValidationError({"customer": ["Large invoices need a customer"]})


class CreditLine(Aggregate):
    limit: Money | None = None

    @invariant.post
    def limit_is_required(self):
        if self.limit is None:
            raise ValidationError({"limit": ["Limit is required"]})


class Basket(Aggregate):
    lines: list["BasketLine"] = field(default_factory=list)

    @invariant.post
    def must_have_a_line(self):
        if not self.lines:
            raise ValidationError({"_entity": ["Basket needs a line"]})

    @invariant.post
    def line_price_must_not_be_negative(self):
        for line in self.lines:
            if line.price is not None and line.price.amount < 0:
                raise ValidationError({"_entity": ["Price cannot be negative"]})


class BasketLine(Entity, part_of=Basket):
    price: Money | None = None
    tags: list["LineTag"] = field(default_factory=list)


class LineTag(Entity, part_of=BasketLine):
    label: str | None = field(max_length=20, default=None)


class Score(Aggregate):
    points: int | None = None

    @invariant.post
    def points_must_not_be_negative(self):
        # Fails with TypeError when points is None.
        if self.points < 0:
            raise ValidationError({"points": ["Points cannot be negative"]})


class Playlist(Aggregate):
    tags: list[str] = field(default_factory=list)
    settings: dict[str, Any] | list[Any] = field(default_factory=dict)

    @invariant.post
    def tags_must_not_be_banned(self):
        if "banned" in (self.tags or []):
            raise ValidationError({"tags": ["Tag is banned"]})


class Size(ValueObject):
    width: int | None = None


class Maker(Aggregate):
    name: str | None = field(max_length=50, default=None)


class UnitState(Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    RETIRED = "RETIRED"


class Touched(Event, part_of="Machine"):
    touched: int | None = None


# Each item is a function that the next pre-check, or the next post-check, of a
# ``Machine`` calls.
pending = []
pending_after = []

# Each item is a function that the next check of a value of ``Machine.code`` calls.
pending_in_validator = []


def run_pending_in_validator(value):
    if pending_in_validator:
        pending_in_validator.pop()()


# ``plate`` and ``cover`` name their link with ``via``. The write of a named link runs
# the pre-check of the machine again, and the write of a default link does not.
class Machine(Aggregate):
    touched: int = 0
    label: str | None = field(max_length=50, default=None)
    speed: int = 1
    tags: list[str] = field(default_factory=list)
    settings: dict[str, int] = field(default_factory=dict)
    zones: set[str] = field(default_factory=set)
    code: str | None = field(default=None, validators=[run_pending_in_validator])
    size: Size | None = None
    maker = _Reference(Maker)
    units: list["Unit"] = field(default_factory=list)
    plate: "Plate | None" = field(default=None, via="fixed_to")

    @invariant.pre
    def run_pending_change(self):
        if pending:
            pending.pop()(self)

    @invariant.post
    def run_pending_change_after(self):
        if pending_after:
            pending_after.pop()(self)

    @invariant.post
    def machine_must_be_good(self):
        if (
            self.label == "bad"
            or "bad" in self.tags
            or self.size.width < 0
            # ``del`` of the link removes the attribute.
            or getattr(self, "maker_id", None) == "bad"
            or (self.plate is not None and self.plate.name == "bad")
        ):
            raise ValidationError({"_entity": ["Machine is bad"]})

    @invariant.post
    def units_must_be_good(self):
        for unit in self.units:
            if (
                len(unit.bolts) != 1
                or unit.label == "bad"
                or (unit.size is not None and unit.size.width < 0)
                or (unit.cover is not None and unit.cover.name == "bad")
                or unit.maker_id == "bad"
            ):
                raise ValidationError({"_entity": ["Unit is bad"]})
        if not any(unit.is_main for unit in self.units):
            raise ValidationError({"_entity": ["Machine has no main unit"]})


class Tray(Aggregate):
    note: str = "old"
    cups: list["Cup"] = field(default_factory=list)

    @invariant.post
    def run_pending_change_after(self):
        if pending_after:
            pending_after.pop()(self)


class Cup(Entity, part_of=Tray):
    size: int = 1


class GaugeRead(Event, part_of="Gauge"):
    level: int | None = None


class Gauge(Aggregate, fact_events=True):
    level: int = 0

    @invariant.post
    def run_pending_change_after(self):
        if pending_after:
            pending_after.pop()(self)


class Unit(Entity, part_of=Machine):
    label: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)
    is_main: bool = False
    state: UnitState = field(
        transitions={
            UnitState.IDLE: [UnitState.RUNNING],
            UnitState.RUNNING: [UnitState.RETIRED],
        },
        default=UnitState.IDLE,
    )
    marks: list[str] = field(default_factory=list)
    size: Size | None = None
    maker = _Reference(Maker)
    bolts: list["Bolt"] = field(default_factory=list)
    cover: "Cover | None" = field(default=None, via="fixed_to")


class Bolt(Entity, part_of=Unit):
    name: str | None = field(max_length=50, default=None)


class Cover(Entity, part_of=Unit):
    name: str | None = field(max_length=50, default=None)


class Plate(Entity, part_of=Machine):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Money)
    test_domain.register(Account)
    test_domain.register(AccountRenamed)
    test_domain.register(Order)
    test_domain.register(OrderItem)
    test_domain.register(OrderNote)
    test_domain.register(Customer)
    test_domain.register(Invoice)
    test_domain.register(CreditLine)
    test_domain.register(Basket)
    test_domain.register(BasketLine)
    test_domain.register(LineTag)
    test_domain.register(Score)
    test_domain.register(Playlist)
    for element in (
        Size,
        Maker,
        Machine,
        Touched,
        Unit,
        Bolt,
        Cover,
        Plate,
        Gauge,
        GaugeRead,
        Tray,
        Cup,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def account():
    account = Account(name="Main", balance=10.0)
    current_domain.repository_for(type(account)).add(account)
    return account


def _new_order():
    return Order(
        total=20.0,
        items=[OrderItem(quantity=2, price=5.0), OrderItem(quantity=1, price=10.0)],
        note=OrderNote(text="Leave at the door"),
    )


@pytest.fixture
def order():
    return current_domain.repository_for(Order).add(_new_order())


class TestDirectAssignmentRollsBack:
    def test_failed_assignment_keeps_the_old_value(self, account):
        with pytest.raises(ValidationError) as exc:
            account.balance = -5.0

        assert exc.value.messages == {"balance": ["Balance cannot be negative"]}
        assert account.balance == 10.0

    def test_failed_assignment_does_not_mark_the_aggregate_changed(self, account):
        with pytest.raises(ValidationError):
            account.balance = -5.0

        assert account.state_.is_changed is False

    def test_serialized_forms_show_the_old_value(self, account):
        with pytest.raises(ValidationError):
            account.balance = -5.0

        assert account.to_dict()["balance"] == 10.0
        assert account.model_dump()["balance"] == 10.0

    def test_never_set_field_returns_to_unset(self, account):
        assert "nickname" not in account.model_fields_set

        with pytest.raises(ValidationError):
            account.nickname = "admin"

        assert account.nickname is None
        assert "nickname" not in account.model_fields_set
        assert "nickname" not in account.model_dump(exclude_unset=True)

    def test_a_second_assignment_after_rollback_still_validates(self, account):
        with pytest.raises(ValidationError):
            account.balance = -5.0

        account.balance = 3.0

        assert account.balance == 3.0
        assert account.state_.is_changed is True


class TestAssignmentInsideAMethodRollsBack:
    def test_failed_method_assignment_keeps_the_old_value(self, account):
        with pytest.raises(ValidationError):
            account.withdraw(15.0)

        assert account.balance == 10.0
        assert account.state_.is_changed is False

    def test_earlier_passing_assignment_stays_applied(self, account):
        with pytest.raises(ValidationError):
            account.rename_and_withdraw("Savings", 15.0)

        assert account.name == "Savings"
        assert account.balance == 10.0
        # The rename passed its own post-check and marked the aggregate changed.
        assert account.state_.is_changed is True


class TestChildEntityAssignmentRollsBack:
    def test_has_many_child_field_keeps_the_old_value(self, order):
        item = order.items[0]

        with pytest.raises(ValidationError) as exc:
            item.quantity = 3

        assert exc.value.messages == {"_entity": ["Total must match the items"]}
        assert item.quantity == 2
        assert item.state_.is_changed is False
        assert order.state_.is_changed is False
        assert order.to_dict()["items"][0]["quantity"] == 2

    def test_has_one_child_field_keeps_the_old_value(self, order):
        with pytest.raises(ValidationError) as exc:
            order.note.text = ""

        assert exc.value.messages == {"_entity": ["Note cannot be blank"]}
        assert order.note.text == "Leave at the door"
        assert order.note.state_.is_changed is False


class TestValueObjectAssignmentRollsBack:
    def test_value_object_keeps_its_old_value(self, account):
        old_limit = Money(amount=100.0, currency="USD")
        account.limit = old_limit
        current_domain.repository_for(type(account)).add(account)

        with pytest.raises(ValidationError) as exc:
            account.limit = Money(amount=-1.0, currency="EUR")

        assert exc.value.messages == {"limit": ["Limit cannot be negative"]}
        assert account.limit is old_limit
        assert account.state_.is_changed is False
        assert account.to_dict()["limit"] == {"amount": 100.0, "currency": "USD"}

    def test_never_set_value_object_returns_to_unset(self, account):
        before = account.__dict__.get("limit", "<absent>")

        with pytest.raises(ValidationError):
            account.limit = Money(amount=-1.0, currency="EUR")

        assert account.limit is None
        assert account.__dict__.get("limit", "<absent>") == before
        assert account.state_.is_changed is False


class TestReferenceAssignmentRollsBack:
    def test_reference_and_its_id_attribute_keep_old_values(self):
        good = Customer(name="Good")
        blocked = Customer(name="blocked")
        invoice = Invoice(amount=10.0, customer=good)
        current_domain.repository_for(type(invoice)).add(invoice)

        with pytest.raises(ValidationError) as exc:
            invoice.customer = blocked

        assert exc.value.messages == {"customer": ["Customer is blocked"]}
        assert invoice.customer is good
        assert invoice.customer_id == good.id
        assert invoice.state_.is_changed is False

    def test_never_set_reference_returns_to_unset(self):
        blocked = Customer(name="blocked")
        invoice = Invoice(amount=10.0)
        current_domain.repository_for(type(invoice)).add(invoice)

        with pytest.raises(ValidationError):
            invoice.customer = blocked

        assert invoice.customer is None
        assert invoice.customer_id is None
        assert invoice.state_.is_changed is False

    def test_reference_set_to_none_keeps_old_values(self):
        good = Customer(name="Good")
        invoice = Invoice(amount=500.0, customer=good)
        current_domain.repository_for(type(invoice)).add(invoice)

        with pytest.raises(ValidationError) as exc:
            invoice.customer = None

        assert exc.value.messages == {"customer": ["Large invoices need a customer"]}
        assert invoice.customer is good
        assert invoice.customer_id == good.id
        assert invoice.state_.is_changed is False


class TestWritesThatRunNoInvariant:
    @pytest.mark.parametrize(
        "write",
        [
            lambda invoice: setattr(invoice, "customer_id", None),
            lambda invoice: delattr(invoice, "customer"),
        ],
        ids=["assign_reference_id", "delete_reference"],
    )
    def test_the_next_change_raises_the_error(self, write):
        invoice = Invoice(amount=200, customer=Customer(name="Acme"))

        write(invoice)

        assert invoice.customer is None
        with pytest.raises(ValidationError) as exc:
            invoice.amount = 300
        assert exc.value.messages == {"customer": ["Large invoices need a customer"]}

    def test_deleting_a_field_runs_no_invariant(self, machine):
        ran = []
        pending.append(ran.append)
        pending_after.append(ran.append)

        del machine.label

        assert "label" not in machine.__dict__
        assert ran == []

    def test_assigning_the_default_link_of_a_child_runs_no_invariant(self, machine):
        unit = machine.units[0]
        ran = []
        pending.append(ran.append)
        pending_after.append(ran.append)

        unit.machine_id = "other"

        assert unit.machine_id == "other"
        assert ran == []


class TestValueObjectSetToNoneRollsBack:
    def test_value_object_set_to_none_keeps_old_values(self):
        old_limit = Money(amount=50.0, currency="USD")
        credit = CreditLine(limit=old_limit)
        current_domain.repository_for(type(credit)).add(credit)

        with pytest.raises(ValidationError):
            credit.limit = None

        assert credit.limit is old_limit
        assert credit.state_.is_changed is False


@pytest.fixture
def basket():
    basket = Basket(
        lines=[
            BasketLine(
                price=Money(amount=5.0, currency="USD"),
                tags=[LineTag(label="gift")],
            )
        ]
    )
    current_domain.repository_for(type(basket)).add(basket)
    return basket


class TestAssociationAssignmentRollsBack:
    def test_has_one_assignment_keeps_the_old_child(self, order):
        old_note = order.note
        changes_before = order._temp_cache["note"].change

        with pytest.raises(ValidationError) as exc:
            order.note = OrderNote(text="")

        assert exc.value.messages == {"_entity": ["Note cannot be blank"]}
        assert order.note is old_note
        assert order.note.text == "Leave at the door"
        assert order._temp_cache["note"].change == changes_before
        assert order.state_.is_changed is False

    def test_never_assigned_has_one_returns_to_unset(self):
        order = Order(total=0.0)
        current_domain.repository_for(type(order)).add(order)
        assert "note" not in order._temp_cache

        with pytest.raises(ValidationError):
            order.note = OrderNote(text="")

        assert order.note is None
        assert "note" not in order._temp_cache
        assert order.state_.is_changed is False

    def test_has_many_assignment_keeps_the_old_children(self, order):
        old_items = list(order.items)
        added_before = dict(order._temp_cache["items"].added)

        with pytest.raises(ValidationError):
            order.items = [OrderItem(quantity=1, price=1.0)]

        assert order.items == old_items
        assert order._temp_cache["items"].added == added_before
        assert order.state_.is_changed is False

    def test_has_many_assignment_to_empty_list_keeps_the_children(self, order):
        old_items = list(order.items)

        with pytest.raises(ValidationError):
            order.items = []

        assert order.items == old_items
        assert order._temp_cache["items"].removed == {}

    def test_failed_add_keeps_the_old_children(self, order):
        old_items = list(order.items)

        with pytest.raises(ValidationError):
            order.items.append(OrderItem(quantity=1, price=1.0))

        assert order.items == old_items
        assert order._temp_cache["items"].added == {}

    def test_failed_remove_keeps_the_children(self, order):
        old_items = list(order.items)

        with pytest.raises(ValidationError):
            order.items.remove(order.items[0])

        assert order.items == old_items
        assert order._temp_cache["items"].removed == {}

    def test_failed_remove_keeps_the_grandchildren(self, basket):
        line = basket.lines[0]
        tag = line.tags[0]

        with pytest.raises(ValidationError) as exc:
            basket.lines.remove(line)

        assert exc.value.messages == {"_entity": ["Basket needs a line"]}
        assert basket.lines == [line]
        assert line.tags == [tag]
        assert line._temp_cache["tags"].removed == {}

    def test_rejected_has_one_child_is_left_unlinked(self, order):
        rejected = OrderNote(text="")

        with pytest.raises(ValidationError):
            order.note = rejected

        assert rejected._root is None
        assert rejected._owner is None
        assert rejected.order_id is None
        assert rejected.__dict__.get("order") is None

    def test_rejected_has_many_child_is_left_unlinked(self, order):
        rejected = OrderItem(quantity=1, price=1.0)

        with pytest.raises(ValidationError):
            order.items.append(rejected)

        assert rejected._root is None
        assert rejected._owner is None
        assert rejected.order_id is None

    def test_add_snapshots_only_the_owner_and_the_new_child(self, order):
        new_item = OrderItem(quantity=1, price=1.0)
        descriptor = order._get_class_descriptor(Order, "items")

        snapshots = order._snapshot_association_change(
            order, "items", descriptor, new_item
        )

        assert [entry.entity for entry in snapshots] == [order, new_item]

    def test_successful_add_and_remove_still_apply(self, order):
        new_item = OrderItem(quantity=0, price=1.0)

        order.items.append(new_item)
        assert new_item in order.items

        order.items.remove(new_item)
        assert new_item not in order.items


def _extend(order):
    order.items.extend([OrderItem(quantity=1, price=1.0)])


def _pop(order):
    order.items.pop()


def _clear(order):
    order.items.clear()


def _delete_first(order):
    del order.items[0]


def _delete_slice(order):
    del order.items[0:1]


def _assign(order):
    order.items = [order.items[0], OrderItem(quantity=1, price=1.0)]


def _record(order):
    changes = order._temp_cache["items"]
    return dict(changes.added), dict(changes.updated), dict(changes.removed)


class TestChildListChangeRollsBack:
    @pytest.mark.parametrize("is_saved", [False, True], ids=["new", "saved"])
    @pytest.mark.parametrize("in_block", [False, True], ids=["alone", "in_block"])
    @pytest.mark.parametrize(
        "change", [_extend, _pop, _clear, _delete_first, _delete_slice, _assign]
    )
    def test_failed_change_restores_the_list_and_its_record(
        self, change, in_block, is_saved
    ):
        order = _new_order()
        if is_saved:
            current_domain.repository_for(Order).add(order)
        items = order.items
        children = list(items)
        before = _record(order)

        with pytest.raises(ValidationError) as exc:
            if in_block:
                with atomic_change(order):
                    change(order)
                    in_the_block = _record(order)
            else:
                change(order)

        if in_block:
            assert in_the_block != before
        assert exc.value.messages == {"_entity": ["Total must match the items"]}
        assert order.items is items
        assert len(items) == 2
        assert all(item is child for item, child in zip(items, children, strict=True))
        assert _record(order) == before
        assert [item.order_id for item in items] == [order.id, order.id]
        assert order.state_.is_changed is False


class TestValueObjectOnChildEntityRollsBack:
    def test_child_value_object_keeps_the_old_value(self, basket):
        line = basket.lines[0]
        old_price = line.price

        with pytest.raises(ValidationError) as exc:
            line.price = Money(amount=-1.0, currency="USD")

        assert exc.value.messages == {"_entity": ["Price cannot be negative"]}
        assert line.price is old_price
        assert line.state_.is_changed is False


class TestListFieldAssignmentRollsBack:
    def test_assigning_a_new_list_keeps_the_old_one(self):
        playlist = Playlist(tags=["rock"])

        with pytest.raises(ValidationError):
            playlist.tags = [*playlist.tags, "banned"]

        assert playlist.tags == ["rock"]


class TestNonValidationErrorRollsBack:
    def test_invariant_raising_another_error_still_undoes_the_assignment(self):
        score = Score(points=1)
        current_domain.repository_for(type(score)).add(score)

        with pytest.raises(TypeError):
            score.points = None

        assert score.points == 1
        assert score.state_.is_changed is False

        score.points = 2
        assert score.points == 2


class TestControls:
    def test_valid_assignment_applies_and_marks_changed(self, account):
        account.balance = 4.0

        assert account.balance == 4.0
        assert account.state_.is_changed is True

    def test_pre_check_failure_leaves_the_value_untouched(self):
        account = Account(name="frozen", balance=10.0)
        current_domain.repository_for(type(account)).add(account)

        with pytest.raises(ValidationError) as exc:
            account.balance = 4.0

        assert exc.value.messages == {"_entity": ["Account is frozen"]}
        assert account.balance == 10.0
        assert account.state_.is_changed is False

    def test_type_error_leaves_the_value_untouched(self, account):
        with pytest.raises(ValidationError) as exc:
            account.balance = "not a number"

        assert "balance" in exc.value.messages
        assert account.balance == 10.0
        assert account.state_.is_changed is False


class TestAtomicChangeRollsBack:
    def test_fields_changed_in_the_block_return_to_block_entry(self, account):
        with pytest.raises(ValidationError):
            with atomic_change(account):
                account.name = "Renamed"
                account.balance = -5.0

        assert account.name == "Main"
        assert account.balance == 10.0
        assert account.state_.is_changed is False

    def test_a_change_to_another_aggregate_stays(self, account):
        other = Account(name="Savings", balance=10)

        with pytest.raises(ValidationError):
            with atomic_change(account):
                other.balance = 20
                account.balance = -1

        assert other.balance == 20

    def test_child_fields_and_associations_return_to_block_entry(self, order):
        old_items = list(order.items)
        first = old_items[0]
        added_before = dict(order._temp_cache["items"].added)

        with pytest.raises(ValidationError):
            with atomic_change(order):
                first.quantity = 3
                order.items.append(OrderItem(quantity=1, price=1.0))
                order.items.remove(old_items[1])
                order.total = 25.0

        assert order.items == old_items
        assert first.quantity == 2
        assert first.state_.is_changed is False
        assert order.total == 20.0
        assert order._temp_cache["items"].added == added_before
        assert order._temp_cache["items"].removed == {}
        assert order.state_.is_changed is False

    def test_children_linked_in_the_block_are_unlinked(self, order):
        new_item = OrderItem(quantity=1, price=1.0)
        new_note = OrderNote(text="Ring twice")

        with pytest.raises(ValidationError):
            with atomic_change(order):
                order.items.append(new_item)
                order.note = new_note
                order.total = -1.0

        for child in (new_item, new_note):
            assert child._root is None
            assert child._owner is None
            assert child.order_id is None
            assert child.state_.is_changed is False

    def test_events_raised_in_the_block_are_discarded(self, account):
        with pytest.raises(ValidationError):
            with atomic_change(account):
                account.name = "Renamed"
                account.raise_(AccountRenamed(name="Renamed"))
                account.balance = -5.0

        assert account.name == "Main"
        assert account._events == []

    def test_error_inside_the_block_keeps_its_changes(self, account):
        with pytest.raises(RuntimeError):
            with atomic_change(account):
                account.balance = 3.0
                raise RuntimeError("stop")

        assert account.balance == 3.0
        assert account.state_.is_changed is True

    def test_a_failed_exit_check_replaces_an_error_inside_the_block(self, account):
        with pytest.raises(ValidationError) as exc:
            with atomic_change(account):
                account.balance = -5.0
                raise RuntimeError("stop")

        assert exc.value.messages == {"balance": ["Balance cannot be negative"]}
        assert account.balance == 10.0
        assert account.state_.is_changed is False

    def test_an_invariant_error_of_another_type_replaces_an_error_inside_the_block(
        self,
    ):
        score = Score(points=1)

        with pytest.raises(TypeError):
            with atomic_change(score):
                score.points = None
                raise RuntimeError("stop")

        assert score.points == 1

    def test_a_failed_pre_invariant_stops_the_block_before_its_body(self):
        account = Account(name="frozen", balance=10.0)
        ran = []

        with pytest.raises(ValidationError) as exc:
            with atomic_change(account):
                ran.append("body")

        assert exc.value.messages == {"_entity": ["Account is frozen"]}
        assert ran == []

    def test_in_place_changes_to_list_and_dict_fields_are_undone(self):
        playlist = Playlist(tags=["rock"], settings={"shuffle": True})
        current_domain.repository_for(type(playlist)).add(playlist)

        with pytest.raises(ValidationError):
            with atomic_change(playlist):
                playlist.tags.append("banned")
                playlist.settings["shuffle"] = False

        assert playlist.tags == ["rock"]
        assert playlist.settings == {"shuffle": True}
        assert playlist.state_.is_changed is False

    def test_child_missing_from_the_cache_on_entry_is_restored(self, test_domain):
        repository = test_domain.repository_for(Order)
        stored = Order(total=5.0, items=[OrderItem(quantity=1, price=5.0)])
        repository.add(stored)
        order = repository.get(stored.id)
        # The block's entry checks walk every association, which loads the
        # children again before the entry snapshot is taken.
        order._state.fields_cache.pop("items")

        with pytest.raises(ValidationError):
            with atomic_change(order):
                item = order.items[0]
                item.quantity = 3

        assert item.quantity == 1
        assert item.state_.is_changed is False

    def test_passing_block_keeps_its_changes(self, order):
        with atomic_change(order):
            order.items.append(OrderItem(quantity=1, price=1.0))
            order.total = 21.0

        assert order.total == 21.0
        assert len(order.items) == 3


class TestSnapshotsAreTakenOnlyWhenUsable:
    def test_assignment_outside_a_block_takes_a_snapshot(self, account):
        snapshots = account._snapshot_assignment(account)

        assert [entry.entity for entry in snapshots] == [account]

    def test_assignment_inside_a_block_takes_no_snapshot(self, account):
        with atomic_change(account):
            assert account._snapshot_assignment(account) == []

    def test_association_change_inside_a_block_takes_a_snapshot(self, order):
        new_item = OrderItem(quantity=1, price=1.0)
        descriptor = order._get_class_descriptor(Order, "items")

        with atomic_change(order):
            snapshots = order._snapshot_association_change(
                order, "items", descriptor, new_item
            )

        assert [entry.entity for entry in snapshots] == [order, new_item]

    def test_association_change_with_checks_off_and_no_block_takes_none(self, order):
        new_item = OrderItem(quantity=1, price=1.0)
        descriptor = order._get_class_descriptor(Order, "items")
        order._disable_invariant_checks = True

        snapshots = order._snapshot_association_change(
            order, "items", descriptor, new_item
        )

        assert snapshots == []


class TestNestedAtomicChange:
    def test_inner_block_leaves_checks_off_for_the_outer_block(self, account):
        with atomic_change(account):
            with atomic_change(account):
                pass
            assert account._disable_invariant_checks is True

        assert account._disable_invariant_checks is False
        assert account._atomic_snapshots == []

    def test_outer_block_undoes_changes_the_inner_block_passed(self, account):
        with pytest.raises(ValidationError):
            with atomic_change(account):
                with atomic_change(account):
                    account.balance = 4.0
                account.balance = -1.0

        assert account.balance == 10.0
        assert account._disable_invariant_checks is False

    def test_inner_block_runs_the_post_invariants_at_its_own_exit(self, account):
        reached = []

        with pytest.raises(ValidationError) as exc:
            with atomic_change(account):
                with atomic_change(account):
                    account.balance = -1.0
                reached.append("after the inner block")
                account.balance = 5.0

        assert exc.value.messages == {"balance": ["Balance cannot be negative"]}
        assert reached == []
        assert account.balance == 10.0

    def test_inner_block_skips_the_pre_invariants(self, account):
        with atomic_change(account):
            account.name = "frozen"
            with atomic_change(account):
                account.balance = 4.0

        assert account.balance == 4.0
        with pytest.raises(ValidationError, match="Account is frozen"):
            account.balance = 5.0


@pytest.fixture(autouse=True)
def no_pending_change():
    queues = (pending, pending_after, pending_in_validator)
    for queue in queues:
        queue.clear()
    yield
    for queue in queues:
        queue.clear()


@pytest.fixture(params=["new", "stored"])
def machine(request, test_domain):
    machine = Machine(
        label="ok",
        tags=["steel"],
        size=Size(width=1),
        maker=Maker(id="maker-1", name="Acme"),
        plate=Plate(name="brass"),
        units=[
            Unit(
                label=label,
                size=Size(width=2),
                bolts=[Bolt(name="m4")],
                cover=Cover(name="lid"),
                is_main=label == "second",
            )
            for label in ("first", "second")
        ],
    )
    if request.param == "stored":
        repository = test_domain.repository_for(Machine)
        repository.add(machine)
        machine = repository.get(machine.id)
        assert not machine.state_.is_new
    return machine


def _state_of(machine):
    """Return everything a failed write must leave as it was."""

    def entity_state(entity):
        return {
            "object": id(entity),
            "root": id(entity._root),
            "owner": id(entity._owner),
            "values": {
                name: value
                for name, value in entity.__dict__.items()
                if isinstance(value, (str, int, Enum, type(None)))
            },
            "flags": (
                entity.state_.is_new,
                entity.state_.is_changed,
                entity.state_.is_destroyed,
                entity._has_joined,
            ),
            "fields_set": set(entity.model_fields_set),
            "links": {
                name: id(value)
                for name, value in entity.state_.fields_cache.items()
                if not isinstance(value, list)
            },
            "changes": {
                name: {slot: _ids(getattr(changes, slot)) for slot in changes.__slots__}
                for name, changes in entity._temp_cache.items()
            },
        }

    def _ids(value):
        if isinstance(value, dict):
            return {key: id(child) for key, child in value.items()}
        return value if isinstance(value, str) else id(value)

    # The first read loads the children of a stored machine.
    as_dict = machine.to_dict()
    children = [
        child
        for unit in machine.units
        for child in (unit, unit.cover, *unit.bolts)
        if child is not None
    ]
    return {
        "dict": as_dict,
        "tags": id(machine.tags),
        "size": id(machine.size),
        "events": [id(event) for event in machine._events],
        "event_position": machine._event_position,
        "entities": [
            entity_state(entity) for entity in (machine, machine.plate, *children)
        ],
    }


def _good_unit():
    return Unit(label="extra", bolts=[Bolt(name="m5")])


def _touch(machine):
    machine.touched = 1


def _add_unit(machine):
    machine.units.append(_good_unit())


def _delete_reference(machine):
    del machine.maker


def _delete_reference_id(machine):
    del machine.maker_id


def _set_reference_id_then_append(machine):
    machine.maker_id = "maker-2"
    machine.tags.append("new")


def _touch_and_raise_event(machine):
    machine.touched = 1
    machine.raise_(Touched(touched=1))


def _change_in_block(machine):
    with atomic_change(machine):
        machine.touched = 1
        machine.units[0].note = "changed"


PRE_CHECK_CHANGES = {
    "root_field": _touch,
    "list_append": lambda machine: machine.tags.append("new"),
    "value_object": lambda machine: setattr(machine, "size", Size(width=9)),
    "reference_id": lambda machine: setattr(machine, "maker_id", "maker-2"),
    "reference_delete": _delete_reference,
    "reference_id_delete": _delete_reference_id,
    "sibling_field": lambda machine: setattr(machine.units[0], "note", "changed"),
    "same_child_field": lambda machine: setattr(machine.units[-1], "note", "changed"),
    "add": _add_unit,
    "append": lambda machine: machine.units.append(_good_unit()),
    "remove": lambda machine: machine.units.remove(machine.units[0]),
    "atomic_change": _change_in_block,
    "reference_id_then_list_append": _set_reference_id_then_append,
    "event": _touch_and_raise_event,
}

# Each function takes the machine and its last unit.
FAILING_WRITES = {
    "child_field": lambda machine, unit: setattr(unit, "label", "bad"),
    "child_add": lambda machine, unit: unit.bolts.append(Bolt(name="m6")),
    "child_remove": lambda machine, unit: unit.bolts.remove(unit.bolts[0]),
    "child_append": lambda machine, unit: unit.bolts.append(Bolt(name="m6")),
    "child_value_object": lambda machine, unit: setattr(unit, "size", Size(width=-1)),
    "child_has_one": lambda machine, unit: setattr(unit, "cover", Cover(name="bad")),
    "child_reference": lambda machine, unit: setattr(
        unit, "maker", Maker(id="bad", name="Bad")
    ),
    "root_field": lambda machine, unit: setattr(machine, "label", "bad"),
    "root_list_append": lambda machine, unit: machine.tags.append("bad"),
    "root_value_object": lambda machine, unit: setattr(machine, "size", Size(width=-1)),
    "root_reference": lambda machine, unit: setattr(
        machine, "maker", Maker(id="bad", name="Bad")
    ),
    "root_has_one": lambda machine, unit: setattr(machine, "plate", Plate(name="bad")),
    "root_add": lambda machine, unit: machine.units.append(Unit(label="bad")),
    "root_remove": lambda machine, unit: machine.units.remove(unit),
}


# Writes to a field that holds no child entity. Each value passes every check.
FIELD_WRITES = {
    "root_field": lambda machine: setattr(machine, "speed", 2),
    "root_value_object": lambda machine: setattr(machine, "size", Size(width=5)),
    "root_reference": lambda machine: setattr(
        machine, "maker", Maker(id="maker-2", name="Apex")
    ),
    "root_list_append": lambda machine: machine.tags.append("new"),
    "root_dict_item": lambda machine: machine.settings.update(power=5),
    "root_set_add": lambda machine: machine.zones.add("north"),
    "child_field": lambda machine: setattr(machine.units[1], "label", "fine"),
    "child_value_object": lambda machine: setattr(
        machine.units[1], "size", Size(width=5)
    ),
    "child_reference": lambda machine: setattr(
        machine.units[1], "maker", Maker(id="maker-2", name="Apex")
    ),
    "child_list_append": lambda machine: machine.units[1].marks.append("new"),
    "child_has_one_field": lambda machine: setattr(machine.plate, "name", "steel"),
    "child_bolt_field": lambda machine: setattr(
        machine.units[1].bolts[0], "name", "m8"
    ),
    "child_cover_field": lambda machine: setattr(machine.units[1].cover, "name", "cap"),
}
ROOT_FIELD_WRITES = {
    name: write for name, write in FIELD_WRITES.items() if name.startswith("root")
}
CHILD_FIELD_WRITES = {
    name: write for name, write in FIELD_WRITES.items() if name.startswith("child")
}


def _delete_sibling_note(machine):
    del machine.units[0].note


# Changes to an entity that none of the ``FIELD_WRITES`` assigns.
SIBLING_CHANGES = {
    "field": lambda machine: setattr(machine.units[0], "note", "changed"),
    "value_object": lambda machine: setattr(machine.units[0], "size", Size(width=9)),
    "list_append": lambda machine: machine.units[0].marks.append("late"),
    "field_delete": _delete_sibling_note,
    "reference_id": lambda machine: setattr(machine.units[0], "maker_id", "maker-3"),
}


def _then_refuse(change):
    """Return an invariant body that runs ``change`` and refuses the write."""

    def change_and_refuse(machine):
        change(machine)
        raise ValidationError({"_entity": ["Refused"]})

    return change_and_refuse


class TestPreCheckChangeRollsBack:
    @pytest.mark.parametrize("write", FAILING_WRITES.values(), ids=FAILING_WRITES)
    @pytest.mark.parametrize(
        "change", PRE_CHECK_CHANGES.values(), ids=PRE_CHECK_CHANGES
    )
    def test_failed_write_undoes_the_change_of_the_pre_check(
        self, machine, change, write
    ):
        unit = machine.units[-1]
        before = _state_of(machine)
        pending.append(change)

        with pytest.raises(ValidationError) as exc:
            write(machine, unit)

        assert pending == []
        assert exc.value.messages["_entity"][0] in (
            "Machine is bad",
            "Unit is bad",
            "Machine has no main unit",
        )
        assert _state_of(machine) == before
        assert machine._open_writes == []

    @pytest.mark.parametrize(
        "write",
        [FAILING_WRITES["child_field"], FAILING_WRITES["child_add"]],
        ids=["child_field", "child_add"],
    )
    def test_unit_added_by_the_pre_check_is_unlinked(self, machine, write):
        added = _good_unit()
        pending.append(lambda machine: machine.units.append(added))

        with pytest.raises(ValidationError):
            write(machine, machine.units[1])

        assert pending == []
        assert len(machine.units) == 2
        assert added._root is None
        assert added._owner is None
        assert added.machine_id is None

    def test_value_the_field_refuses_undoes_the_change_of_the_pre_check(self, machine):
        before = _state_of(machine)
        pending.append(_touch)

        with pytest.raises(ValidationError) as exc:
            machine.speed = "not a number"

        assert pending == []
        assert "speed" in exc.value.messages
        assert _state_of(machine) == before

    @pytest.mark.parametrize(
        "write",
        [
            lambda machine: setattr(machine, "label", "fine"),
            lambda machine: setattr(machine, "size", Size(width=3)),
            lambda machine: machine.units.append(_good_unit()),
        ],
        ids=["field", "value_object", "add"],
    )
    def test_pre_check_that_raises_undoes_its_own_change(self, machine, write):
        def touch_and_refuse(machine):
            _touch(machine)
            raise ValidationError({"_entity": ["Refused"]})

        before = _state_of(machine)
        pending.append(touch_and_refuse)

        with pytest.raises(ValidationError) as exc:
            write(machine)

        assert pending == []
        assert exc.value.messages == {"_entity": ["Refused"]}
        assert _state_of(machine) == before
        assert machine._open_writes == []

    @pytest.mark.parametrize(
        "write",
        [
            lambda unit: setattr(unit, "label", "fine"),
            lambda unit: setattr(unit, "size", Size(width=3)),
            lambda unit: unit.machine.units.append(_good_unit()),
        ],
        ids=["field", "value_object", "add"],
    )
    def test_passing_write_keeps_the_change_of_the_pre_check(
        self, machine, write, test_domain
    ):
        pending.append(_touch)

        write(machine.units[1])

        assert pending == []
        assert machine.touched == 1
        assert machine._open_writes == []
        repository = test_domain.repository_for(Machine)
        repository.add(machine)
        assert repository.get(machine.id).touched == 1

    def test_failed_write_keeps_the_changes_of_earlier_writes(self, machine):
        pending.append(_touch)
        machine.units[0].note = "kept"
        pending.append(lambda machine: setattr(machine, "touched", 2))

        with pytest.raises(ValidationError):
            machine.units[1].label = "bad"

        assert pending == []
        assert machine.touched == 1
        assert machine.units[0].note == "kept"
        assert machine.units[1].label == "second"

    def test_pre_check_cannot_save_its_own_aggregate(self, machine, test_domain):
        repository = test_domain.repository_for(Machine)
        pending.append(repository.add)
        before = _state_of(machine)

        with pytest.raises(IncorrectUsageError):
            machine.label = "fine"

        assert pending == []
        assert _state_of(machine) == before
        assert machine._open_writes == []

    @pytest.mark.parametrize("write", ["child_add", "child_remove", "root_add"])
    def test_failed_association_call_undoes_the_change_of_the_post_check(
        self, machine, write
    ):
        unit = machine.units[-1]
        before = _state_of(machine)
        # A write to ``maker_id`` runs no checks, so it cannot fail and undo itself.
        pending_after.append(PRE_CHECK_CHANGES["reference_id"])

        with pytest.raises(ValidationError):
            FAILING_WRITES[write](machine, unit)

        assert pending_after == []
        assert _state_of(machine) == before

    @pytest.mark.parametrize("write", ["replace_plate", "reorder_units"])
    def test_failed_association_change_restores_the_state_of_a_current_child(
        self, machine, write
    ):
        machine.units.append(_good_unit())
        child, name = (
            (machine.plate, "name")
            if write == "replace_plate"
            else (machine.units[0], "note")
        )
        before = _state_of(machine)

        def edit_and_fail(machine):
            setattr(child, name, "edited")
            raise ValidationError({"_entity": ["Refused"]})

        pending_after.append(edit_and_fail)

        with pytest.raises(ValidationError, match="Refused"):
            if write == "replace_plate":
                machine.plate = Plate(name="new")
            else:
                machine.units = list(reversed(machine.units))

        assert pending_after == []
        assert child.state_.is_changed is False
        assert _state_of(machine) == before

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    @pytest.mark.parametrize("write", ["replace_plate", "reorder_units"])
    def test_failed_association_change_restores_a_child_the_post_check_deleted(
        self, machine, write, test_domain
    ):
        child = machine.plate if write == "replace_plate" else machine.units[0]
        before = _state_of(machine)
        destroyed = []

        def delete_and_fail(machine):
            test_domain.repository_for(type(child))._dao.delete(child)
            destroyed.append(child.state_.is_destroyed)
            raise ValidationError({"_entity": ["Refused"]})

        pending_after.append(delete_and_fail)

        with pytest.raises(ValidationError, match="Refused"):
            if write == "replace_plate":
                machine.plate = Plate(name="new")
            else:
                machine.units = list(reversed(machine.units))

        assert destroyed == [True]
        assert child.state_.is_destroyed is False
        assert _state_of(machine) == before

    def test_post_check_of_an_add_cannot_save_its_own_aggregate(
        self, machine, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        pending_after.append(repository.add)
        before = _state_of(machine)

        with pytest.raises(IncorrectUsageError):
            machine.units.append(_good_unit())

        assert pending_after == []
        assert _state_of(machine) == before

    @pytest.mark.parametrize(
        "write",
        [lambda machine: machine.units.append(_good_unit()), *FIELD_WRITES.values()],
        ids=["root_add", *FIELD_WRITES],
    )
    @pytest.mark.parametrize("stage", ["pre", "post"])
    def test_invariant_cannot_commit_its_saved_aggregate(
        self, machine, stage, write, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        with UnitOfWork() as uow:
            machine.speed = 3
            repository.add(machine)
            before = _state_of(machine)
            queue = pending if stage == "pre" else pending_after
            queue.append(lambda machine: uow.commit())

            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                write(machine)

            assert queue == []
            assert uow.in_progress
            assert _state_of(machine) == before

        assert repository.get(machine.id).speed == 3

    @pytest.mark.parametrize("write", ["child_has_one", "root_has_one"])
    def test_failed_has_one_assignment_undoes_a_change_of_the_second_pre_check(
        self, machine, write
    ):
        """Linking the new child to its parent runs the pre-check a second time."""
        unit = machine.units[-1]
        before = _state_of(machine)
        pending.extend([_touch, lambda machine: None])

        with pytest.raises(ValidationError):
            FAILING_WRITES[write](machine, unit)

        assert pending == []
        assert _state_of(machine) == before

    @pytest.mark.parametrize("write", ["child_field", "child_add", "child_append"])
    @pytest.mark.parametrize("change", ["root_field", "atomic_change"])
    def test_failed_write_undoes_the_change_of_a_nested_pre_check(
        self, machine, change, write
    ):
        """The write in the first pre-check runs the second one, which makes the change."""
        unit = machine.units[-1]
        before = _state_of(machine)
        pending.extend([PRE_CHECK_CHANGES[change], PRE_CHECK_CHANGES["sibling_field"]])

        with pytest.raises(ValidationError):
            FAILING_WRITES[write](machine, unit)

        assert pending == []
        assert _state_of(machine) == before

    @pytest.mark.parametrize("queue", [pending, pending_after], ids=["pre", "post"])
    def test_change_to_another_aggregate_stays(self, machine, queue):
        maker = Maker(name="Acme")
        queue.append(lambda machine: setattr(maker, "name", "Apex"))

        with pytest.raises(ValidationError):
            machine.label = "bad"

        assert queue == []
        assert machine.label == "ok"
        assert maker.name == "Apex"

    @pytest.mark.parametrize(
        ("write", "kept"),
        [
            (lambda machine: setattr(machine, "speed", 2), True),
            (lambda machine: setattr(machine, "size", Size(width=5)), True),
            (
                lambda machine: setattr(
                    machine, "maker", Maker(id="maker-2", name="Apex")
                ),
                True,
            ),
            (lambda machine: machine.units.append(_good_unit()), False),
            (lambda machine: setattr(machine, "plate", Plate(name="new")), False),
        ],
        ids=["simple", "value_object", "reference", "child_add", "has_one"],
    )
    def test_in_place_change_of_the_post_check_to_another_field(
        self, machine, write, kept
    ):
        def append_and_fail(machine):
            machine.tags.append("late")
            raise ValidationError({"_entity": ["Refused"]})

        units = len(machine.units)
        plate = machine.plate
        pending_after.append(append_and_fail)

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert machine.tags == (["steel", "late"] if kept else ["steel"])
        assert machine.speed == 1
        assert machine.size == Size(width=1)
        assert machine.maker_id == "maker-1"
        assert len(machine.units) == units
        assert machine.plate is plate

    @pytest.mark.parametrize(
        "write", ["child_field", "child_value_object", "child_reference"]
    )
    def test_in_place_change_of_the_post_check_to_an_assigned_child_stays(
        self, machine, write
    ):
        unit = machine.units[1]
        pending_after.append(_then_refuse(lambda machine: unit.marks.append("late")))

        with pytest.raises(ValidationError, match="Refused"):
            FIELD_WRITES[write](machine)

        assert pending_after == []
        assert unit.marks == ["late"]
        assert unit.label == "second"
        assert unit.size == Size(width=2)
        assert unit.maker_id is None

    def test_in_place_change_is_undone_after_a_pre_check_changed_the_entity(
        self, machine
    ):
        pending.append(_touch)
        pending_after.append(_then_refuse(lambda machine: machine.tags.append("late")))

        with pytest.raises(ValidationError, match="Refused"):
            machine.speed = 2

        assert pending == []
        assert pending_after == []
        assert machine.tags == ["steel"]

    def test_change_at_the_start_of_a_block_stays(self, machine):
        events = len(machine._events)
        pending.append(_touch_and_raise_event)

        with pytest.raises(ValidationError), atomic_change(machine):
            machine.label = "bad"

        assert pending == []
        assert machine.label == "ok"
        assert machine.touched == 1
        assert len(machine._events) == events + 1

    @pytest.mark.parametrize("write", ["field", "has_one"])
    def test_save_error_names_the_invariant(self, machine, write, test_domain):
        repository = test_domain.repository_for(Machine)
        # An assignment to a single child field also refuses a save in its post-check.
        (pending if write == "field" else pending_after).append(repository.add)

        with pytest.raises(IncorrectUsageError, match="inside an invariant"):
            if write == "field":
                machine.label = "fine"
            else:
                machine.plate = Plate(name="steel")

        assert pending == []
        assert pending_after == []

    @pytest.mark.parametrize(
        "copy_of",
        [
            copy.deepcopy,
            lambda machine: machine.model_copy(deep=True),
            lambda machine: machine.model_copy(update={"speed": 1}, deep=True),
            lambda machine: pickle.loads(pickle.dumps(machine)),
        ],
        ids=["deepcopy", "model_copy", "model_copy-update", "pickle"],
    )
    @pytest.mark.parametrize(
        "write",
        [
            lambda machine: setattr(machine, "label", "fine"),
            lambda machine: machine.units.append(_good_unit()),
        ],
        ids=["field", "add"],
    )
    def test_copy_made_by_the_pre_check_can_be_saved(
        self, machine, copy_of, write, test_domain
    ):
        copies = []
        pending.append(lambda machine: copies.append(copy_of(machine)))

        write(machine)

        assert len(copies) == 1
        copies[0].touched = 5
        repository = test_domain.repository_for(Machine)
        repository.add(copies[0])
        assert repository.get(machine.id).touched == 5


class TestPostCheckChangeRollsBack:
    """A refused field write undoes what a ``post`` invariant changed for it."""

    @pytest.mark.parametrize("write", FIELD_WRITES.values(), ids=FIELD_WRITES)
    @pytest.mark.parametrize("change", SIBLING_CHANGES.values(), ids=SIBLING_CHANGES)
    def test_change_to_another_entity_is_undone(self, machine, change, write):
        before = _state_of(machine)
        pending_after.append(_then_refuse(change))

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert _state_of(machine) == before
        assert machine._open_writes == []

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    @pytest.mark.parametrize("write", FIELD_WRITES.values(), ids=FIELD_WRITES)
    def test_entity_changed_before_the_write_stays_changed(
        self, machine, write, test_domain
    ):
        machine.units[0].note = "kept"
        before = _state_of(machine)
        pending_after.append(_then_refuse(SIBLING_CHANGES["value_object"]))

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert machine.units[0].state_.is_changed is True
        assert _state_of(machine) == before
        repository = test_domain.repository_for(Machine)
        repository.add(machine)
        stored = repository.get(machine.id)
        assert {unit.label: unit.note for unit in stored.units} == {
            "first": "kept",
            "second": None,
        }

    @pytest.mark.parametrize(
        "write", CHILD_FIELD_WRITES.values(), ids=CHILD_FIELD_WRITES
    )
    @pytest.mark.parametrize(
        "change",
        ["root_field", "list_append", "value_object", "add", "remove", "atomic_change"],
    )
    def test_change_to_the_aggregate_is_undone_and_never_stored(
        self, machine, change, write, test_domain
    ):
        before = _state_of(machine)
        pending_after.append(_then_refuse(PRE_CHECK_CHANGES[change]))

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert _state_of(machine) == before

        # Changing each entity makes the save write every row.
        machine.label = "later"
        for unit in machine.units:
            unit.note = "later"
        repository = test_domain.repository_for(Machine)
        repository.add(machine)
        stored = repository.get(machine.id)
        assert stored.label == "later"
        assert stored.touched == 0
        assert stored.tags == ["steel"]
        assert stored.size == Size(width=1)
        assert sorted(
            (unit.label, unit.note, unit.size.width, unit.maker_id, unit.marks)
            for unit in stored.units
        ) == [("first", "later", 2, None, []), ("second", "later", 2, None, [])]

    @pytest.mark.parametrize("write", ROOT_FIELD_WRITES.values(), ids=ROOT_FIELD_WRITES)
    def test_change_of_a_nested_post_check_is_undone(self, machine, write):
        """The write in the first post-check runs the second one, which makes a change too."""
        before = _state_of(machine)
        # The queue pops its last item first.
        pending_after.extend(
            [SIBLING_CHANGES["field"], _then_refuse(SIBLING_CHANGES["value_object"])]
        )

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert _state_of(machine) == before

    @pytest.mark.parametrize("write", FIELD_WRITES.values(), ids=FIELD_WRITES)
    def test_passing_write_keeps_the_change(self, machine, write, test_domain):
        pending_after.append(SIBLING_CHANGES["field"])

        write(machine)

        assert pending_after == []
        assert machine._open_writes == []
        assert machine.units[0].note == "changed"
        repository = test_domain.repository_for(Machine)
        repository.add(machine)
        stored = repository.get(machine.id)
        assert stored.to_dict() == machine.to_dict()
        assert [unit.note for unit in stored.units if unit.label == "first"] == [
            "changed"
        ]

    @pytest.mark.parametrize("write", FIELD_WRITES.values(), ids=FIELD_WRITES)
    @pytest.mark.parametrize("refuses", [True, False], ids=["refuses", "passes"])
    def test_post_check_cannot_save_its_own_aggregate(
        self, machine, refuses, write, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        is_new = machine.state_.is_new
        before = _state_of(machine)
        pending_after.append(
            _then_refuse(repository.add) if refuses else repository.add
        )

        with pytest.raises(IncorrectUsageError, match="inside an invariant"):
            write(machine)

        assert pending_after == []
        assert _state_of(machine) == before
        assert machine._open_writes == []
        if is_new:
            with pytest.raises(ObjectNotFoundError):
                repository.get(machine.id)
        else:
            assert repository.get(machine.id).to_dict() == before["dict"]

    def test_new_list_assigned_to_another_field_is_undone(self, machine):
        before = _state_of(machine)
        pending_after.append(
            _then_refuse(
                lambda machine: setattr(machine, "tags", [*machine.tags, "late"])
            )
        )

        with pytest.raises(ValidationError, match="Refused"):
            machine.speed = 2

        assert pending_after == []
        assert machine.tags == ["steel"]
        assert _state_of(machine) == before

    def test_write_passes_when_the_post_check_catches_the_save_error(
        self, machine, test_domain
    ):
        def try_to_save(machine):
            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                repository.add(machine)

        repository = test_domain.repository_for(Machine)
        pending_after.append(try_to_save)

        machine.label = "fine"

        assert pending_after == []
        assert machine.label == "fine"
        assert machine._open_writes == []
        repository.add(machine)
        assert repository.get(machine.id).label == "fine"


def _set_bolt_name(machine):
    machine.units[0].bolts[0].name = "m9"


class TestRollbackInsideARefusedWrite:
    """A later save stores what the aggregate holds, after the invariant rolled back an earlier save."""

    @pytest.mark.parametrize("timing", ["before", "after"])
    @pytest.mark.parametrize(
        "change",
        [
            SIBLING_CHANGES["field"],
            _set_bolt_name,
            PRE_CHECK_CHANGES["add"],
            PRE_CHECK_CHANGES["remove"],
            lambda machine: setattr(machine, "plate", Plate(name="new")),
            lambda machine: setattr(machine, "plate", None),
        ],
        ids=["field", "bolt", "add", "remove", "replace_plate", "clear_plate"],
    )
    @pytest.mark.parametrize(
        "write",
        [
            FIELD_WRITES["root_field"],
            FIELD_WRITES["child_field"],
            FIELD_WRITES["child_reference"],
            lambda machine: machine.units.append(_good_unit()),
            lambda machine: setattr(machine, "plate", Plate(name="steel")),
        ],
        ids=["root_field", "child_field", "child_reference", "add", "has_one"],
    )
    def test_next_save_stores_every_entity(
        self, machine, write, change, timing, test_domain
    ):
        def change_and_roll_back(machine):
            if timing == "before":
                change(machine)
            uow.rollback()
            if timing == "after":
                change(machine)

        repository = test_domain.repository_for(Machine)
        machine.units[0].note = "edited"
        uow = UnitOfWork()
        uow.start()
        repository.add(machine)
        before = _without_version(machine)
        pending_after.append(_then_refuse(change_and_roll_back))

        with pytest.raises(ValidationError, match="Refused"):
            write(machine)

        assert pending_after == []
        assert _without_version(machine) == before
        repository.add(machine)
        assert _by_label(repository.get(machine.id)) == _by_label(machine)

    def test_next_save_after_a_failed_block_stores_every_entity(
        self, machine, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        machine.units[0].note = "edited"
        uow = UnitOfWork()
        uow.start()
        repository.add(machine)
        before = _without_version(machine)

        with pytest.raises(ValidationError), atomic_change(machine):
            uow.rollback()
            machine.label = "bad"

        assert _without_version(machine) == before
        repository.add(machine)
        assert _by_label(repository.get(machine.id)) == _by_label(machine)

    def test_change_undone_after_a_second_save_is_written_back(
        self, machine, test_domain
    ):
        """The row holds the change that the validator made, and the refusal undoes it."""

        def roll_back_save_and_refuse():
            uow.rollback()
            machine.touched = 9
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        uow = UnitOfWork()
        uow.start()
        repository.add(machine)
        machine.label = "edited"
        pending_in_validator.append(roll_back_save_and_refuse)

        with pytest.raises(ValidationError, match="Refused"):
            machine.code = "x"

        assert pending_in_validator == []
        assert repository.get(machine.id).touched == 9
        repository.add(machine)
        assert repository.get(machine.id).touched == 0
        assert _by_label(repository.get(machine.id)) == _by_label(machine)

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    @pytest.mark.parametrize("rolls_back", [True, False])
    def test_change_to_an_unchanged_aggregate_undone_after_a_save_is_written_back(
        self, machine, rolls_back, test_domain
    ):
        def save_and_refuse():
            if rolls_back:
                uow.rollback()
            machine.touched = 9
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        uow = UnitOfWork()
        uow.start()
        repository.add(machine)
        assert not machine.state_.is_changed
        pending_in_validator.append(save_and_refuse)

        with pytest.raises(ValidationError, match="Refused"):
            machine.code = "x"

        assert pending_in_validator == []
        assert machine.touched == 0
        repository.add(machine)
        if not rolls_back:
            uow.commit()
        assert repository.get(machine.id).touched == 0

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_change_to_an_unchanged_child_undone_after_a_save_is_written_back(
        self, machine, test_domain
    ):
        def roll_back_save_and_refuse():
            uow.rollback()
            machine.units[0].note = "draft"
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        uow = UnitOfWork()
        uow.start()
        machine.speed = 2
        repository.add(machine)
        pending.append(_open_block)
        pending_in_validator.append(roll_back_save_and_refuse)

        with pytest.raises(ValidationError, match="Refused"):
            machine.code = "x"

        assert pending == pending_in_validator == []
        assert machine.units[0].note is None
        repository.add(machine)
        assert _by_label(repository.get(machine.id)) == _by_label(machine)

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_child_first_stored_by_a_save_before_the_refusal_is_not_inserted_again(
        self, machine, test_domain
    ):
        """The unit that holds the new bolt is itself unchanged, so no save writes it."""

        def roll_back_save_and_refuse():
            uow.rollback()
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        uow = UnitOfWork()
        uow.start()
        machine.speed = 2
        repository.add(machine)
        machine.units[0].bolts = [Bolt(name="m8")]
        pending.append(_open_block)
        pending_in_validator.append(roll_back_save_and_refuse)

        with pytest.raises(ValidationError, match="Refused"):
            machine.code = "x"

        assert pending == pending_in_validator == []
        repository.add(machine)
        assert _by_label(repository.get(machine.id)) == _by_label(machine)


def _open_block(machine):
    """Open and close a block, so the write that runs this can undo a change to any entity."""
    with atomic_change(machine):
        pass


def _without_version(machine):
    """Return the values of ``machine`` without its version, which a rollback sets back."""
    values = machine.to_dict()
    del values["_version"]
    return values


def _by_label(machine):
    """Return the values of ``machine``, with its units in the order of their labels."""
    values = machine.to_dict()
    assert len(values["units"]) > 0
    values["units"].sort(key=lambda unit: unit["label"])
    return values


class TestSaveOfAShallowCopyInsideAnOpenChange:
    """A shallow copy holds the child entities of the aggregate it was copied from."""

    @pytest.mark.parametrize("open_change", ["post", "atomic_change"])
    def test_copy_with_a_child_to_write_stores_nothing(
        self, machine, open_change, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        machine.units[0].note = "edited"
        is_new = machine.state_.is_new

        def save_copy(machine):
            shallow = copy.copy(machine)
            shallow.__dict__["touched"] = 7
            shallow.state_._mark_changed()
            with pytest.raises(IncorrectUsageError):
                repository.add(shallow)

        with UnitOfWork():
            if open_change == "post":
                pending_after.append(save_copy)
                machine.label = "fine"
            else:
                with atomic_change(machine):
                    save_copy(machine)

        assert pending_after == []
        if is_new:
            with pytest.raises(ObjectNotFoundError):
                repository.get(machine.id)
        else:
            assert repository.get(machine.id).touched == 0

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_copy_with_no_child_to_write_is_saved(self, machine, test_domain):
        def save_copy(machine):
            shallow = copy.copy(machine)
            shallow.touched = 7
            repository.add(shallow)

        repository = test_domain.repository_for(Machine)
        assert len(machine.units) == 2
        pending_after.append(save_copy)

        machine.label = "fine"

        assert pending_after == []
        assert repository.get(machine.id).touched == 7

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    @pytest.mark.parametrize(
        "remove",
        [
            lambda machine: machine.units.remove(machine.units[0]),
            lambda machine: setattr(machine, "plate", None),
            lambda machine: setattr(machine, "plate", Plate(name="steel")),
            lambda machine: setattr(machine.units[0], "cover", None),
        ],
        ids=["unit", "plate", "replaced_plate", "cover"],
    )
    def test_copy_with_a_removed_child_deletes_nothing(
        self, machine, remove, test_domain
    ):
        def remove_and_save_copy(machine):
            remove(machine)
            shallow = copy.copy(machine)
            with pytest.raises(IncorrectUsageError):
                repository.add(shallow)
            raise ValidationError({"_entity": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        before = _by_label(repository.get(machine.id))
        pending_after.append(remove_and_save_copy)

        with UnitOfWork():
            with pytest.raises(ValidationError, match="Refused"):
                machine.label = "fine"

        assert pending_after == []
        assert _by_label(repository.get(machine.id)) == before

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_copy_with_a_child_added_back_and_saved_is_saved(
        self, machine, test_domain
    ):
        repository = test_domain.repository_for(Machine)
        unit = machine.units[0]
        machine.units.remove(unit)
        machine.units.append(unit)
        test_domain.repository_for(Unit)._dao.save(unit)
        assert not unit.state_.is_changed

        with atomic_change(machine):
            shallow = copy.copy(machine)
            shallow.touched = 7
            repository.add(shallow)

        assert repository.get(machine.id).touched == 7


class TestPreCheckEventsRollBack:
    def _stored(self, test_domain):
        messages = test_domain.event_store.read("$all")
        return [
            message
            for message in messages
            if message.metadata.headers.type == Touched.__type__
        ]

    def test_retry_after_a_failed_write_stores_the_event_once(
        self, machine, test_domain
    ):
        pending.append(_touch_and_raise_event)
        with pytest.raises(ValidationError):
            machine.label = "bad"
        pending.append(_touch_and_raise_event)
        machine.label = "fine"

        repository = test_domain.repository_for(Machine)
        repository.add(machine)

        assert pending == []
        assert len(self._stored(test_domain)) == 1
        assert repository.get(machine.id).touched == 1

    def test_event_raised_before_the_failed_write_stays(self, machine, test_domain):
        machine.raise_(Touched(touched=0))
        pending.append(_touch_and_raise_event)

        with pytest.raises(ValidationError):
            machine.units[1].bolts.append(Bolt(name="m6"))

        assert pending == []
        assert [event.touched for event in machine._events] == [0]

    def test_pre_check_that_raises_drops_its_event(self, machine):
        def raise_event_and_refuse(machine):
            machine.raise_(Touched(touched=1))
            raise ValidationError({"_entity": ["Refused"]})

        pending.append(raise_event_and_refuse)

        with pytest.raises(ValidationError):
            machine.label = "fine"

        assert pending == []
        assert machine._events == []

    def test_repeat_save_in_one_unit_of_work_raises(self, machine, test_domain):
        def touch_and_save(machine):
            _touch_and_raise_event(machine)
            repository.add(machine)

        repository = test_domain.repository_for(Machine)
        with UnitOfWork():
            machine.speed = 2
            repository.add(machine)
            pending_after.append(touch_and_save)
            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                machine.label = "fine"

        assert pending_after == []
        stored = repository.get(machine.id)
        assert (stored.speed, stored.label, stored.touched) == (2, "ok", 0)
        assert self._stored(test_domain) == []

    def test_rollback_of_an_earlier_save_drops_the_event_of_the_failed_write(
        self, machine, test_domain
    ):
        def roll_back(machine):
            _touch_and_raise_event(machine)
            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                repository.add(machine)
            uow.rollback()

        repository = test_domain.repository_for(Machine)
        version = machine._version
        uow = UnitOfWork()
        uow.start()
        machine.speed = 2
        machine.raise_(Touched(touched=0))
        repository.add(machine)
        pending_after.append(_then_refuse(roll_back))
        with pytest.raises(ValidationError, match="Refused"):
            machine.label = "fine"

        assert pending_after == []
        assert [event.touched for event in machine._events] == [0]
        assert machine._version == version

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_save_after_a_rollback_in_the_post_check_raises(self, machine, test_domain):
        def roll_back_and_save(machine):
            uow.rollback()
            retry.start()
            _touch_and_raise_event(machine)
            repository.add(machine)

        repository = test_domain.repository_for(Machine)
        uow, retry = UnitOfWork(), UnitOfWork()
        uow.start()
        machine.speed = 2
        repository.add(machine)
        pending_after.append(roll_back_and_save)
        with pytest.raises(IncorrectUsageError, match="inside an invariant"):
            machine.label = "fine"
        retry.commit()

        assert pending_after == []
        assert machine._events == []
        stored = repository.get(machine.id)
        assert (stored.speed, stored.label, stored.touched) == (1, "ok", 0)
        assert self._stored(test_domain) == []

    def test_rollback_that_removes_a_fact_event_drops_the_event_of_the_failed_write(
        self, test_domain
    ):
        def roll_back(gauge):
            gauge.raise_(GaugeRead(level=1))
            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                repository.add(gauge)
            uow.rollback()

        repository = test_domain.repository_for(Gauge)
        gauge = Gauge(level=1)
        uow = UnitOfWork()
        uow.start()
        repository.add(gauge)
        assert len(gauge._events) == 1
        pending_after.append(_then_refuse(roll_back))
        with pytest.raises(ValidationError, match="Refused"):
            gauge.level = 2

        assert pending_after == []
        assert gauge._events == []

    @pytest.mark.parametrize("saved_before", [False, True], ids=["first", "repeat"])
    def test_save_in_a_field_validator_keeps_its_event(
        self, machine, saved_before, test_domain
    ):
        """A repeat save in one unit of work leaves the version as it is."""

        def save_and_refuse():
            _touch_and_raise_event(machine)
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        with UnitOfWork():
            if saved_before:
                machine.speed = 2
                repository.add(machine)
            pending_in_validator.append(save_and_refuse)
            with pytest.raises(ValidationError, match="Refused"):
                machine.code = "x"

        assert pending_in_validator == []
        assert repository.get(machine.id).touched == 1
        assert len(self._stored(test_domain)) == 1

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    @pytest.mark.parametrize("in_unit_of_work", [False, True])
    def test_save_in_a_field_validator_keeps_the_version_it_stored(
        self, machine, in_unit_of_work, test_domain
    ):
        def save_and_refuse():
            machine.raise_(Touched(touched=1))
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        pending_in_validator.append(save_and_refuse)
        # Inside a unit of work, the events stay on the aggregate until the commit.
        with UnitOfWork() if in_unit_of_work else nullcontext():
            with pytest.raises(ValidationError, match="Refused"):
                machine.code = "x"
            assert pending_in_validator == []

            machine.label = "final"
            repository.add(machine)

        assert repository.get(machine.id).label == "final"
        assert len(self._stored(test_domain)) == 1

    def test_save_of_an_aggregate_unpickled_in_another_process_keeps_its_event(
        self, machine, test_domain, monkeypatch
    ):
        def save_and_refuse():
            _touch_and_raise_event(machine)
            repository.add(machine)
            raise ValidationError({"code": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        monkeypatch.setattr("protean.core.entity._save_numbers", count(50))
        machine.speed = 2
        repository.add(machine)
        pickled = pickle.dumps(machine)
        # A new process numbers its saves from 1.
        monkeypatch.setattr("protean.core.entity._save_numbers", count(1))
        machine = pickle.loads(pickled)

        with UnitOfWork():
            pending_in_validator.append(save_and_refuse)
            with pytest.raises(ValidationError, match="Refused"):
                machine.code = "x"

        assert pending_in_validator == []
        assert repository.get(machine.id).touched == 1
        assert len(self._stored(test_domain)) == 1

    def test_save_that_rolls_back_in_a_field_validator_drops_its_event(
        self, machine, test_domain, monkeypatch
    ):
        def refuse_children(aggregate):
            raise ValidationError({"_entity": ["Refused"]})

        def raise_event_and_save():
            machine.raise_(Touched(touched=1))
            repository.add(machine)

        repository = test_domain.repository_for(Machine)
        monkeypatch.setattr(repository, "_sync_children", refuse_children)
        before = _state_of(machine)
        pending_in_validator.append(raise_event_and_save)

        with pytest.raises(ValidationError, match="Refused"):
            machine.code = "x"

        assert pending_in_validator == []
        assert _state_of(machine) == before
        assert self._stored(test_domain) == []

    def test_failed_block_keeps_the_version_a_rollback_set(self, machine, test_domain):
        repository = test_domain.repository_for(Machine)
        version = machine._version
        uow = UnitOfWork()
        uow.start()
        machine.speed = 2
        repository.add(machine)
        with pytest.raises(ValidationError):
            with atomic_change(machine):
                machine.raise_(Touched(touched=1))
                uow.rollback()
                machine.label = "bad"

        assert machine._events == []
        assert machine._version == version

    @pytest.mark.parametrize("machine", ["stored"], indirect=True)
    def test_save_in_the_exit_check_of_a_block_raises_and_stores_nothing(
        self, machine, test_domain
    ):
        def save_and_fail(machine):
            repository.add(machine)
            raise ValidationError({"_entity": ["Refused"]})

        repository = test_domain.repository_for(Machine)
        touched = machine.touched
        with UnitOfWork():
            pending_after.append(save_and_fail)
            with pytest.raises(IncorrectUsageError, match="inside an invariant"):
                with atomic_change(machine):
                    _touch_and_raise_event(machine)
            assert machine._events == []
            assert machine.touched == touched

        assert pending_after == []
        assert repository.get(machine.id).touched == touched
        assert self._stored(test_domain) == []


class TestStatusCheckOfABlock:
    """The status check of a block compares with the block's own snapshots only."""

    def test_block_opened_by_a_pre_check(self, machine):
        unit = machine.units[0]
        machine.units.remove(unit)

        def change_and_change_back(machine):
            with atomic_change(machine):
                unit.state = UnitState.RUNNING
                unit.machine_id = None
                unit.state = UnitState.IDLE

        pending.append(change_and_change_back)
        machine.label = "fine"

        assert pending == []
        assert machine.label == "fine"
        assert unit.state is UnitState.IDLE

    def test_removed_child_written_by_its_link_id(self, machine):
        unit = machine.units[0]
        machine.units.remove(unit)

        with atomic_change(machine):
            unit.state = UnitState.RUNNING
            unit.machine_id = None
            unit.state = UnitState.IDLE

        assert unit.state is UnitState.IDLE


def _flags(entity):
    state = entity.state_
    return state.is_new, state.is_persisted, state.is_changed, state.is_destroyed


class TestInvariantThatMarksAChild:
    @pytest.mark.parametrize(
        "name", ["mark_new", "mark_saved", "mark_changed", "mark_destroyed"]
    )
    @pytest.mark.parametrize(
        "write",
        [
            lambda tray: tray.cups.append(Cup(size=3)),
            lambda tray: tray.cups.remove(tray.cups[1]),
            lambda tray: setattr(tray, "note", "new"),
        ],
        ids=["append", "remove", "assign"],
    )
    def test_the_write_raises_and_changes_nothing(self, test_domain, write, name):
        """An invariant that sets a flag of a child fails the write (#3277)."""
        repository = test_domain.repository_for(Tray)
        tray = repository.add(Tray(cups=[Cup(size=1), Cup(size=2)]))
        tray = repository.get(tray.id)
        cups = list(tray.cups)
        assert len(cups) == 2
        pending_after.append(lambda tray: getattr(tray.cups[0].state_, name)())

        with pytest.raises(AttributeError, match=name):
            write(tray)

        assert pending_after == []
        assert tray.cups == cups
        assert tray.note == "old"
        assert _flags(cups[0]) == (False, True, False, False)

        repository.add(tray)
        stored = repository.get(tray.id)
        assert sorted(cup.size for cup in stored.cups) == [1, 2]
        assert stored.note == "old"
