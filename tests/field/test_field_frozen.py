"""A ``field(frozen=True)`` field refuses every assignment after construction."""

import inspect
import typing
from enum import Enum

import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import (
    IncorrectUsageError,
    InvalidOperationError,
    ValidationError,
)
from protean.fields import Auto, DateTime, HasMany, String, field

FROZEN = ["is frozen and cannot be changed"]


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CANCELLED = "CANCELLED"


class Account(Aggregate):
    signup_channel: str = field(max_length=20, frozen=True)
    region: str = field(default="eu", frozen=True)
    nickname: str | None = field(default=None)


class Coupon(Aggregate):
    code = String(max_length=10, identifier=True, frozen=True)


class Order(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
        frozen=True,
    )


class Ticket(Aggregate):
    ticket_id: str = field(identifier=True)
    label = String(max_length=20, frozen=True)


class Cart(Aggregate):
    lines = HasMany("Line")


class Line(Entity, part_of=Cart):
    sku: str = field(frozen=True)


class PremiumAccount(Account):
    tier: str = field(default="gold")


class GuardedAccount(Aggregate):
    signup_channel: str = field(frozen=True)

    @invariant.pre
    def record_precheck(self):
        type(self).prechecks.append(self.signup_channel)


GuardedAccount.prechecks = []


def make_ref() -> str:
    return "REF-1"


class Receipt(Aggregate):
    ref: str = field(default_factory=make_ref, init=False, frozen=True)


class Signup(Aggregate):
    email = String(max_length=254)
    created_at = DateTime(auto_now_add=True, frozen=True)


class NumberedInvoice(Aggregate):
    number = Auto(identifier=True, increment=True, frozen=True)
    channel: str = field(default="web", frozen=True)

    @invariant.post
    def switch_channel_once_numbered(self):
        if self.number is not None and self.channel == "web":
            self.channel = "store"


class Invoice(Aggregate):
    number = Auto(identifier=True, increment=True, frozen=True)
    customer = String(max_length=50)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Account,
        Coupon,
        Order,
        Ticket,
        Cart,
        Line,
        PremiumAccount,
        GuardedAccount,
        Receipt,
        Signup,
        NumberedInvoice,
        Invoice,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


class TestFrozenParameter:
    def test_field_takes_frozen_defaulting_to_false(self):
        assert inspect.signature(field).parameters["frozen"].default is False

    def test_every_overload_takes_frozen_defaulting_to_false(self):
        overloads = typing.get_overloads(field)
        assert len(overloads) == 2
        for overload in overloads:
            assert inspect.signature(overload).parameters["frozen"].default is False

    def test_field_without_frozen_sets_no_option(self):
        assert "frozen" not in field().options

    def test_field_with_frozen_false_sets_no_option(self):
        assert "frozen" not in field(frozen=False).options

    def test_field_with_frozen_true_sets_the_option(self):
        assert field(frozen=True).options["frozen"] is True

    def test_spec_records_frozen(self):
        specs = Account.__protean_field_meta__
        assert specs["signup_channel"].frozen is True
        assert specs["nickname"].frozen is False


class TestAssignmentAfterConstruction:
    def test_construction_sets_the_field(self):
        account = Account(signup_channel="web")
        assert account.signup_channel == "web"

    def test_a_new_value_raises_and_keeps_the_old_one(self):
        account = Account(signup_channel="web")

        with pytest.raises(ValidationError) as exc:
            account.signup_channel = "store"

        assert exc.value.messages == {"signup_channel": FROZEN}
        assert account.signup_channel == "web"

    def test_the_error_carries_no_code(self):
        account = Account(signup_channel="web")

        with pytest.raises(ValidationError) as exc:
            account.signup_channel = "store"

        assert exc.value.code is None
        assert exc.value.codes == []

    def test_delete_raises_and_keeps_the_value(self):
        account = Account(signup_channel="web")

        with pytest.raises(ValidationError) as exc:
            del account.signup_channel

        assert exc.value.messages == {"signup_channel": FROZEN}
        assert account.signup_channel == "web"

    def test_a_truthy_non_bool_does_not_freeze_the_legacy_form(self):
        assert String(frozen=1).frozen is False

    def test_the_value_it_holds_raises(self):
        account = Account(signup_channel="web")

        with pytest.raises(ValidationError) as exc:
            account.signup_channel = "web"

        assert "signup_channel" in exc.value.messages

    def test_the_default_is_set_and_then_frozen(self):
        account = Account(signup_channel="web")
        assert account.region == "eu"

        with pytest.raises(ValidationError) as exc:
            account.region = "us"

        assert exc.value.messages == {"region": FROZEN}
        assert account.region == "eu"

    def test_a_field_that_is_not_frozen_still_assigns(self):
        account = Account(signup_channel="web")
        account.nickname = "Al"
        assert account.nickname == "Al"

    def test_the_legacy_form_refuses_assignment(self):
        ticket = Ticket(ticket_id="T1", label="first")

        with pytest.raises(ValidationError) as exc:
            ticket.label = "second"

        assert exc.value.messages == {"label": FROZEN}
        assert ticket.label == "first"

    def test_a_subclass_refuses_an_inherited_frozen_field(self):
        account = PremiumAccount(signup_channel="web")

        with pytest.raises(ValidationError) as exc:
            account.signup_channel = "store"

        assert exc.value.messages == {"signup_channel": FROZEN}

    def test_the_check_runs_before_the_invariants(self):
        account = GuardedAccount(signup_channel="web")
        GuardedAccount.prechecks.clear()

        with pytest.raises(ValidationError):
            account.signup_channel = "store"

        assert GuardedAccount.prechecks == []


class TestChildEntity:
    def test_attached_child_refuses_assignment(self):
        line = Line(sku="A-1")
        cart = Cart(lines=[line])
        assert cart.lines[0] is line

        with pytest.raises(ValidationError) as exc:
            line.sku = "B-2"

        assert exc.value.messages == {"sku": FROZEN}
        assert line.sku == "A-1"


class TestRepositoryLoad:
    def test_load_sets_the_stored_value(self, test_domain):
        account = Account(signup_channel="web", region="us")
        repo = test_domain.repository_for(Account)
        repo.add(account)

        loaded = repo.get(account.id)

        assert loaded.signup_channel == "web"
        assert loaded.region == "us"
        with pytest.raises(ValidationError):
            loaded.signup_channel = "store"


class TestOtherChecks:
    def test_identifier_without_frozen_keeps_its_own_refusal(self):
        ticket = Ticket(ticket_id="T1", label="first")

        with pytest.raises(InvalidOperationError):
            ticket.ticket_id = "T2"

    @pytest.mark.parametrize("value", ["A1", "B2"])
    def test_frozen_identifier_raises_the_frozen_message(self, value):
        coupon = Coupon(code="A1")

        with pytest.raises(ValidationError) as exc:
            coupon.code = value

        assert exc.value.messages == {"code": FROZEN}

    def test_frozen_runs_before_the_transition_check(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.PLACED

        assert exc.value.messages == {"status": FROZEN}
        assert order.status == OrderStatus.DRAFT

    def test_frozen_runs_before_the_transition_check_on_a_forbidden_move(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.CANCELLED

        assert exc.value.messages == {"status": FROZEN}
        assert order.status == OrderStatus.DRAFT


class TestSavePath:
    def test_auto_now_add_stamps_on_create_and_holds_on_a_later_save(self, test_domain):
        repo = test_domain.repository_for(Signup)
        signup = Signup(email="a@example.com")
        repo.add(signup)
        stamped = signup.created_at
        assert stamped is not None

        loaded = repo.get(signup.id)
        loaded.email = "b@example.com"
        repo.add(loaded)

        assert repo.get(signup.id).created_at == stamped
        with pytest.raises(ValidationError) as exc:
            loaded.created_at = None
        assert exc.value.messages == {"created_at": FROZEN}

    def test_a_save_fill_lets_no_other_frozen_field_through(self, test_domain):
        invoice = NumberedInvoice()

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(NumberedInvoice).add(invoice)

        assert exc.value.messages == {"channel": FROZEN}
        assert invoice.channel == "web"

    def test_increment_identifier_takes_the_store_value(self, test_domain):
        invoice = Invoice(customer="Acme")
        assert invoice.number is None

        test_domain.repository_for(Invoice).add(invoice)

        assert invoice.number is not None
        with pytest.raises(ValidationError) as exc:
            invoice.number = 999
        assert exc.value.messages == {"number": FROZEN}

    def test_auto_now_with_frozen_raises_at_class_creation(self):
        with pytest.raises(ValidationError) as exc:

            class Profile(Aggregate):
                updated_at = DateTime(auto_now=True, frozen=True)

        assert "frozen" in exc.value.messages["auto_now"][0]


class TestFrozenWithInitFalse:
    def test_no_default_raises_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Session(Aggregate):
                token: str = field(frozen=True, init=False)

        message = str(exc.value)
        assert "`token`" in message
        assert "`default`" in message
        assert "`default_factory`" in message
        assert "| None" not in message

    def test_default_factory_builds_and_holds_its_value(self):
        receipt = Receipt()
        assert receipt.ref == "REF-1"

    def test_optional_annotation_alone_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Note(Aggregate):
                note: str | None = field(init=False, frozen=True)

        assert "`note`" in str(exc.value)
        assert "| None" not in str(exc.value)

    def test_optional_annotation_with_default_none_builds(self, test_domain):
        class Note(Aggregate):
            note: str | None = field(default=None, init=False, frozen=True)

        test_domain.register(Note)
        test_domain.init(traverse=False)
        note = Note()

        assert note.note is None
        with pytest.raises(ValidationError) as exc:
            note.note = "text"
        assert exc.value.messages == {"note": FROZEN}

    def test_auto_field_needs_no_default(self):
        class Badge(Aggregate):
            badge_id = Auto(identifier=True, init=False, frozen=True)

        assert Badge.__protean_field_meta__["badge_id"].frozen is True

    def test_init_false_without_frozen_keeps_its_message(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Session(Aggregate):
                token: str = field(init=False)

        assert "| None" in str(exc.value)
