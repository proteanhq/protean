"""An ``error_messages`` text applies on every element kind and every check path."""

from enum import Enum

import pytest

from protean import (
    Aggregate,
    Command,
    Event,
    Projection,
    Query,
    ValueObject,
    atomic_change,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

LIMIT = {"min_value": "Order at least {min_value}"}


class Stage(Enum):
    NEW = "NEW"
    PLACED = "PLACED"
    DONE = "DONE"


class Order(Aggregate):
    quantity: int = field(default=1, min_value=1, error_messages=LIMIT)
    channel: str = field(
        default="web", frozen=True, error_messages={"frozen": "Channel is fixed"}
    )
    plain_channel: str = field(default="web", frozen=True)
    tags: list[str] = field(
        default_factory=list, frozen=True, error_messages={"frozen": "Tags are fixed"}
    )
    stage: Stage = field(
        default=Stage.NEW,
        transitions={Stage.NEW: [Stage.PLACED], Stage.PLACED: [Stage.DONE]},
        error_messages={"transitions": "Move {transitions}"},
    )
    plain_stage: Stage = field(
        default=Stage.NEW,
        transitions={Stage.NEW: [Stage.PLACED], Stage.PLACED: [Stage.DONE]},
    )


class Account(Aggregate):
    email: str = field(
        max_length=50, unique=True, error_messages={"unique": "Email already taken"}
    )
    plain_email: str = field(max_length=50, unique=True)
    handle: str | None = field(
        default=None,
        max_length=20,
        unique=True,
        error_messages={"unique": "{{handle}} is taken"},
    )


class Member(Aggregate):
    email: str = field(
        identifier=True,
        max_length=50,
        error_messages={"unique": "Member already exists"},
    )


class Quantity(ValueObject):
    amount: int = field(min_value=1, error_messages=LIMIT)


class PlaceOrder(Command, part_of=Order):
    quantity: int = field(min_value=1, error_messages=LIMIT)


class OrderPlaced(Event, part_of=Order):
    quantity: int = field(min_value=1, error_messages=LIMIT)


class Summary(Projection):
    summary_id: str = auto(identifier=True)
    quantity: int = field(default=1, min_value=1, error_messages=LIMIT)


class FindSummaries(Query, part_of=Summary):
    quantity: int = field(min_value=1, error_messages=LIMIT)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        Account,
        Member,
        Quantity,
        PlaceOrder,
        OrderPlaced,
        Summary,
        FindSummaries,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


ORDER_AT_LEAST = {"quantity": ["Order at least 1"]}


@pytest.mark.parametrize("element", [PlaceOrder, OrderPlaced, FindSummaries])
def test_construction_of_a_message_or_query(element):
    with pytest.raises(ValidationError) as exc:
        element(quantity=0)

    assert exc.value.messages == ORDER_AT_LEAST


def test_construction_of_a_value_object():
    with pytest.raises(ValidationError) as exc:
        Quantity(amount=0)

    assert exc.value.messages == {"amount": ["Order at least 1"]}


def test_construction_of_a_projection():
    with pytest.raises(ValidationError) as exc:
        Summary(summary_id="1", quantity=0)

    assert exc.value.messages == ORDER_AT_LEAST


def test_assignment_on_an_aggregate():
    order = Order()

    with pytest.raises(ValidationError) as exc:
        order.quantity = 0

    assert exc.value.messages == ORDER_AT_LEAST
    assert order.quantity == 1


def test_assignment_on_a_projection():
    summary = Summary(summary_id="1")

    with pytest.raises(ValidationError) as exc:
        summary.quantity = 0

    assert exc.value.messages == ORDER_AT_LEAST


class TestFrozen:
    def test_text_replaces_the_default(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.channel = "store"

        assert exc.value.messages == {"channel": ["Channel is fixed"]}

    def test_field_without_a_text_keeps_the_default(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.plain_channel = "store"

        assert exc.value.messages == {
            "plain_channel": ["is frozen and cannot be changed"]
        }

    def test_in_place_change_to_a_list_reports_the_text(self):
        order = Order(tags=["a"])
        current_domain.repository_for(type(order)).add(order)

        with pytest.raises(ValidationError) as exc:
            order.tags.append("b")

        assert exc.value.messages == {"tags": ["Tags are fixed"]}
        assert order.tags == ["a"]


MOVE = (
    "Move {<Stage.NEW: 'NEW'>: [<Stage.PLACED: 'PLACED'>], "
    "<Stage.PLACED: 'PLACED'>: [<Stage.DONE: 'DONE'>]}"
)


class TestTransitions:
    def test_assignment_names_the_declared_map(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.stage = Stage.DONE

        assert exc.value.messages == {"stage": [MOVE]}

    def test_re_entry(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.stage = Stage.NEW

        assert exc.value.messages == {"stage": [MOVE]}

    def test_assignment_from_a_terminal_state(self):
        order = Order()
        order.stage = Stage.PLACED
        order.stage = Stage.DONE

        with pytest.raises(ValidationError) as exc:
            order.stage = Stage.NEW

        assert exc.value.messages == {"stage": [MOVE]}

    def test_atomic_change_exit(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.stage = Stage.DONE

        assert exc.value.messages == {"stage": [MOVE]}

    def test_atomic_change_exit_from_a_terminal_state(self):
        order = Order()
        order.stage = Stage.PLACED
        order.stage = Stage.DONE

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.stage = Stage.NEW

        assert exc.value.messages == {"stage": [MOVE]}

    def test_field_without_a_text_keeps_the_default(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.plain_stage = Stage.DONE

        assert "from 'NEW' to 'DONE'" in exc.value.messages["plain_stage"][0]

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.plain_stage = Stage.DONE

        assert "from 'NEW' to 'DONE'" in exc.value.messages["plain_stage"][0]


class TestUnique:
    def test_a_unique_field(self, test_domain):
        repo = test_domain.repository_for(Account)
        repo.add(Account(email="a@example.com", plain_email="1@example.com"))

        with pytest.raises(ValidationError) as exc:
            repo.add(Account(email="a@example.com", plain_email="2@example.com"))

        assert exc.value.messages == {"email": ["Email already taken"]}

    def test_a_unique_field_without_a_text_keeps_the_default(self, test_domain):
        repo = test_domain.repository_for(Account)
        repo.add(Account(email="a@example.com", plain_email="1@example.com"))

        with pytest.raises(ValidationError) as exc:
            repo.add(Account(email="b@example.com", plain_email="1@example.com"))

        assert exc.value.messages == {
            "plain_email": [
                "Account with plain_email '1@example.com' is already present."
            ]
        }

    def test_double_braces_write_a_literal_brace(self, test_domain):
        repo = test_domain.repository_for(Account)
        repo.add(
            Account(email="a@example.com", plain_email="1@example.com", handle="ann")
        )

        with pytest.raises(ValidationError) as exc:
            repo.add(
                Account(
                    email="b@example.com", plain_email="2@example.com", handle="ann"
                )
            )

        assert exc.value.messages == {"handle": ["{handle} is taken"]}

    def test_an_identifier_field(self, test_domain):
        dao = test_domain.repository_for(Member)._dao
        dao.save(Member(email="a@example.com"))

        with pytest.raises(ValidationError) as exc:
            dao.create(email="a@example.com")

        assert exc.value.messages == {"email": ["Member already exists"]}
