"""An aggregate saved with its field defaults loads back with the same values."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Boolean, Integer, String


class Ticket(BaseAggregate):
    title = String(max_length=50, default="untitled")
    qty = Integer(default="3")
    urgent = Boolean(default=False)
    note = String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)


@pytest.mark.basic_storage
@pytest.mark.usefixtures("db")
def test_an_aggregate_with_defaults_round_trips(test_domain):
    repo = test_domain.repository_for(Ticket)
    ticket = Ticket()
    repo.add(ticket)

    loaded = repo.get(ticket.id)

    assert loaded.title == "untitled"
    assert loaded.qty == 3
    assert loaded.urgent is False
    assert loaded.note is None
    assert loaded.to_dict() == ticket.to_dict()
