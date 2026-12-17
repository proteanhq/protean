"""A method named ``defaults`` is an ordinary method that Protean never calls."""

import pytest

from protean import Aggregate, Projection, ValueObject
from protean.fields import Identifier, String


class Ticket(Aggregate):
    status: String(default="OPEN")

    def defaults(self):
        type(self).calls.append(self)
        self.status = "changed"


class Label(ValueObject):
    text: String(default="plain")

    def defaults(self):
        type(self).calls.append(self)
        object.__setattr__(self, "text", "changed")


class TicketView(Projection):
    ticket_id: Identifier(identifier=True)
    status: String(default="OPEN")

    def defaults(self):
        type(self).calls.append(self)
        self.status = "changed"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Ticket, Label, TicketView):
        element.calls = []
    test_domain.register(Ticket)
    test_domain.register(Label)
    test_domain.register(TicketView)
    test_domain.init(traverse=False)


def test_aggregate_builds_and_the_method_never_runs():
    ticket = Ticket()

    assert ticket.status == "OPEN"
    assert Ticket.calls == []


def test_value_object_builds_and_the_method_never_runs():
    label = Label()

    assert label.text == "plain"
    assert Label.calls == []


def test_projection_builds_and_the_method_never_runs():
    view = TicketView(ticket_id="T1")

    assert view.status == "OPEN"
    assert TicketView.calls == []


def test_the_method_runs_when_called():
    ticket = Ticket()

    ticket.defaults()

    assert ticket.status == "changed"
    assert Ticket.calls == [ticket]
