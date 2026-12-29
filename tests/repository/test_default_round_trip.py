import pytest

from protean import Aggregate
from protean.fields import field


class Ticket(Aggregate):
    title: str = field(max_length=50, default="untitled")
    qty: int = "3"
    urgent: bool = False
    note: str | None = None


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
