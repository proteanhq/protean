"""An ``@apply`` handler sets a frozen field, on the live path and in replay."""

from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, Projection
from protean.core.aggregate import apply
from protean.core.entity import applying_aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import HasMany, Identifier, String, field

FROZEN = "is frozen and cannot be changed"
OUTSIDE_APPLY = "only an `@apply` method may change it"

# The value of ``applying_aggregate`` each ``opened`` run reads.
SEEN: list = []

# The elements outside ``Account`` that the ``meddled`` handler writes to.
TARGETS: dict = {}


class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)
    channel: String(required=True)


class LineAdded(Event, part_of="Account"):
    account_id: Identifier(required=True)
    sku: String(required=True)


class LineRelabelled(Event, part_of="Account"):
    account_id: Identifier(required=True)
    sku: String(required=True)


class AccountBroken(Event, part_of="Account"):
    account_id: Identifier(required=True)


class AccountNested(Event, part_of="Account"):
    account_id: Identifier(required=True)
    channel: String(required=True)


class AccountTagged(Event, part_of="Account"):
    account_id: Identifier(required=True)
    tag: String(required=True)


class AccountMeddled(Event, part_of="Account"):
    account_id: Identifier(required=True)
    target: String(required=True)


class Ledger(Aggregate):
    code: str = field(frozen=True)


class AccountView(Projection):
    account_id: str = field(identifier=True, max_length=50)
    label: str = field(frozen=True)


class Account(Aggregate, event_sourced=True):
    account_id: Identifier(identifier=True)
    channel: str | None = field(default=None, frozen=True)
    tag: str | None = field(default=None)
    lines = HasMany("Line")

    @classmethod
    def open(cls, account_id: str, channel: str) -> "Account":
        account = cls._create_new(account_id=account_id)
        account.raise_(AccountOpened(account_id=account_id, channel=channel))
        return account

    @apply
    def opened(self, event: AccountOpened) -> None:
        SEEN.append(applying_aggregate.get() is self)
        self.account_id = event.account_id
        self.channel = event.channel

    @apply
    def line_added(self, event: LineAdded) -> None:
        line = Line()
        line.sku = event.sku
        self.add_lines(line)

    @apply
    def line_relabelled(self, event: LineRelabelled) -> None:
        self.lines[0].sku = event.sku

    @apply
    def broken(self, event: AccountBroken) -> None:
        raise RuntimeError("handler failed")

    @apply
    def nested(self, event: AccountNested) -> None:
        self._apply(AccountTagged(account_id=event.account_id, tag="inner"))
        self.channel = event.channel

    @apply
    def tagged(self, event: AccountTagged) -> None:
        self.tag = event.tag

    @apply
    def meddled(self, event: AccountMeddled) -> None:
        target, name = TARGETS[event.target]
        setattr(target, name, "HACKED")


class Line(Entity, part_of=Account):
    sku: str | None = field(default=None, frozen=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Account,
        Line,
        AccountOpened,
        LineAdded,
        LineRelabelled,
        AccountBroken,
        AccountNested,
        AccountTagged,
        AccountMeddled,
        Ledger,
        AccountView,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    SEEN.clear()
    TARGETS.clear()


@pytest.fixture
def account() -> Account:
    return Account.open(str(uuid4()), "web")


def test_raise_sets_the_frozen_field(account):
    assert account.channel == "web"


def test_from_events_sets_the_frozen_field(account):
    rebuilt = Account.from_events(account._events)
    assert rebuilt.channel == "web"


def test_direct_assignment_outside_apply_raises(account):
    with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
        account.channel = "store"

    assert account.channel == "web"


def test_rebuilt_aggregate_refuses_a_direct_assignment(account):
    rebuilt = Account.from_events(account._events)

    with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
        rebuilt.channel = "store"

    assert rebuilt.channel == "web"


def test_handler_builds_a_child_and_sets_its_frozen_field(account):
    account.raise_(LineAdded(account_id=account.account_id, sku="A-1"))
    assert [line.sku for line in account.lines] == ["A-1"]

    rebuilt = Account.from_events(account._events)
    assert [line.sku for line in rebuilt.lines] == ["A-1"]


def test_handler_sets_an_attached_child_frozen_field(account):
    account.raise_(LineAdded(account_id=account.account_id, sku="A-1"))
    account.raise_(LineRelabelled(account_id=account.account_id, sku="B-2"))
    assert account.lines[0].sku == "B-2"

    rebuilt = Account.from_events(account._events)
    assert rebuilt.lines[0].sku == "B-2"


def test_attached_child_refuses_a_direct_assignment(account):
    account.raise_(LineAdded(account_id=account.account_id, sku="A-1"))

    with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
        account.lines[0].sku = "B-2"

    assert account.lines[0].sku == "A-1"


def test_a_raising_handler_leaves_no_event_set(account):
    with pytest.raises(RuntimeError):
        account.raise_(AccountBroken(account_id=account.account_id))

    assert applying_aggregate.get() is None
    with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
        account.channel = "store"


def test_a_nested_apply_restores_the_outer_event(account):
    account.raise_(AccountNested(account_id=account.account_id, channel="store"))

    assert account.tag == "inner"
    assert account.channel == "store"
    assert applying_aggregate.get() is None


def test_the_variable_holds_the_running_aggregate(account):
    assert SEEN == [True], "Expected the live handler to see its own aggregate"
    assert applying_aggregate.get() is None

    Account.from_events(account._events)

    assert SEEN == [True, True], "Expected the replayed handler to see its aggregate"
    assert applying_aggregate.get() is None


@pytest.mark.parametrize(
    "target, name, error, message",
    [
        ("ledger", "code", ValidationError, FROZEN),
        ("view", "label", ValidationError, FROZEN),
        ("other_account", "channel", IncorrectUsageError, OUTSIDE_APPLY),
        ("other_line", "sku", IncorrectUsageError, OUTSIDE_APPLY),
    ],
)
def test_handler_write_to_another_element_raises(account, target, name, error, message):
    other = Account.open(str(uuid4()), "web")
    other.raise_(LineAdded(account_id=other.account_id, sku="A-1"))
    TARGETS["ledger"] = (Ledger(code="L-1"), "code")
    TARGETS["view"] = (AccountView(account_id="1", label="first"), "label")
    TARGETS["other_account"] = (other, "channel")
    TARGETS["other_line"] = (other.lines[0], "sku")
    element, _ = TARGETS[target]
    before = getattr(element, name)

    # A frozen field of another aggregate refuses the write. A field of
    # another event-sourced aggregate refuses it first, outside its own handler.
    with pytest.raises(error, match=message):
        account.raise_(AccountMeddled(account_id=account.account_id, target=target))

    assert getattr(element, name) == before
