"""A field assigned from an event never changes the event.

A projection's field holds its own copy, and the copy accepts changes at every
level. A process manager's field keeps the values nested under ``Any``
read-only.
"""

import copy
from typing import Any

import pytest

from protean import Aggregate, Event, ProcessManager, Projection, handle
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.utils.globals import current_domain


class Order(Aggregate):
    name: str


class OrderPlaced(Event, part_of=Order):
    order_id: str
    lines: list[Any] = field(default_factory=list)
    prefs: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    lines: list[Any] = field(default_factory=list)
    prefs: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)


class OrderNotes(Projection):
    order_id: str = auto(identifier=True)
    lines: list[Any] = field(default_factory=list)
    prefs: dict[str, Any] | list[Any] = field(default_factory=dict)


class OrderFulfillment(ProcessManager, stream_categories=["order"]):
    order_id: str = auto(identifier=True)
    lines: list[Any] = field(default_factory=list)
    prefs: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.lines = event.lines


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderSummary)
    test_domain.register(OrderNotes)
    test_domain.register(OrderFulfillment)
    test_domain.init(traverse=False)


@pytest.fixture
def event(register_elements) -> OrderPlaced:
    return OrderPlaced(order_id="1", lines=[["pen"]], prefs={"days": ["mon"]})


HOLDERS = [
    pytest.param(OrderSummary, id="projection"),
    pytest.param(OrderFulfillment, id="process-manager"),
]


@pytest.mark.parametrize("holder_cls", HOLDERS)
def test_the_outer_list_and_dict_change_on_the_holder_only(holder_cls, event):
    holder = holder_cls(order_id="1")
    holder.lines = event.lines
    holder.prefs = event.prefs

    holder.lines.append(["ink"])
    holder.prefs["hour"] = 9

    assert holder.lines == [["pen"], ["ink"]]
    assert holder.prefs == {"days": ["mon"], "hour": 9}
    assert event.lines == [["pen"]]
    assert event.prefs == {"days": ["mon"]}


def test_a_nested_list_on_a_process_manager_refuses_a_change(event):
    holder = OrderFulfillment(order_id="1")
    holder.lines = event.lines
    holder.prefs = event.prefs

    with pytest.raises(IncorrectUsageError):
        holder.lines[0].append("ink")
    with pytest.raises(IncorrectUsageError):
        holder.prefs["days"].append("tue")

    assert (holder.lines, holder.prefs) == ([["pen"]], {"days": ["mon"]})


@pytest.mark.parametrize("projection_cls", [OrderSummary, OrderNotes])
def test_a_nested_list_on_a_projection_accepts_a_change(projection_cls, event):
    holder = projection_cls(order_id="1")
    holder.lines = event.lines
    holder.prefs = event.prefs
    current_domain.repository_for(type(holder)).add(holder)

    holder.lines[0].append("ink")
    holder.prefs["days"].append("tue")

    assert (holder.lines, holder.prefs) == (
        [["pen", "ink"]],
        {"days": ["mon", "tue"]},
    )
    assert holder.state_.is_changed is True
    assert (event.lines, event.prefs) == ([["pen"]], {"days": ["mon"]})


def test_a_dict_the_field_type_names_accepts_changes_on_a_process_manager():
    event = OrderPlaced(order_id="1", rows=[{"n": 1, "days": ["mon"]}])
    holder = OrderFulfillment(order_id="1")
    holder.rows = event.rows

    holder.rows[0]["n"] = 2
    with pytest.raises(IncorrectUsageError):
        holder.rows[0]["days"].append("tue")

    assert holder.rows == [{"n": 2, "days": ["mon"]}]
    assert event.rows == [{"n": 1, "days": ["mon"]}]


def test_every_level_of_a_projection_row_accepts_changes():
    event = OrderPlaced(order_id="1", rows=[{"n": 1, "days": ["mon"]}])
    holder = OrderSummary(order_id="1")
    holder.rows = event.rows

    holder.rows[0]["n"] = 2
    holder.rows[0]["days"].append("tue")

    assert holder.rows == [{"n": 2, "days": ["mon", "tue"]}]
    assert event.rows == [{"n": 1, "days": ["mon"]}]


@pytest.mark.parametrize("holder_cls", HOLDERS)
def test_a_deep_copy_accepts_nested_changes(holder_cls, event):
    holder = holder_cls(order_id="1")
    holder.lines = copy.deepcopy(event.lines)
    holder.prefs = copy.deepcopy(event.prefs)

    holder.lines[0].append("ink")
    holder.prefs["days"].append("tue")

    assert (holder.lines, holder.prefs) == (
        [["pen", "ink"]],
        {"days": ["mon", "tue"]},
    )
    assert (event.lines, event.prefs) == ([["pen"]], {"days": ["mon"]})


def test_a_nested_list_on_a_loaded_process_manager_refuses_a_change(event):
    OrderFulfillment._handle(event)

    holder = OrderFulfillment._load_or_create("1", is_start=False)

    assert holder.lines == [["pen"]]
    with pytest.raises(IncorrectUsageError):
        holder.lines[0].append("ink")
    holder.lines.append(["ink"])
    assert holder.lines == [["pen"], ["ink"]]


def test_a_nested_list_from_a_projection_still_belongs_to_the_projection():
    summary = OrderSummary(order_id="1", lines=[["pen"]])
    current_domain.repository_for(type(summary)).add(summary)
    holder = OrderFulfillment(order_id="1")
    holder.lines = summary.lines

    holder.lines.append(["cap"])
    assert summary.state_.is_changed is False
    holder.lines[0].append("ink")

    assert summary.lines == [["pen", "ink"]]
    assert summary.state_.is_changed is True
