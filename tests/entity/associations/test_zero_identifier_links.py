"""An assignment to a ``via`` link keeps ``0`` and clears the link for an empty value (#3297)."""

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply
from protean.fields import field


class Consignment(Aggregate):
    id: int = field(identifier=True)
    parcels: list["Parcel"] = field(via="sent_in", default_factory=list)
    returns: list["Parcel"] = field(via="returned_in", default_factory=list)


class Parcel(Entity, part_of=Consignment):
    label: str | None = None


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: int


class EntryAdded(Event, part_of="Ledger"):
    label: str


class Ledger(Aggregate, event_sourced=True):
    id: int = field(identifier=True)
    entries: list["Entry"] = field(default_factory=list)

    @apply
    def opened(self, event: LedgerOpened):
        self.id = event.ledger_id

    @apply
    def added(self, event: EntryAdded):
        self.entries.append(Entry(label=event.label))


class Entry(Entity, part_of="Ledger"):
    label: str | None = None


@pytest.mark.parametrize(
    "link, other, kept", [("sent_in", "returned_in", 8), ("returned_in", "sent_in", 7)]
)
@pytest.mark.parametrize(
    "value, expected",
    [
        pytest.param(0, 0, id="zero"),
        pytest.param("0", "0", id="text-zero"),
        pytest.param("", None, id="empty-text"),
        pytest.param(None, None, id="none"),
        pytest.param([], None, id="empty-list"),
        pytest.param((), None, id="empty-tuple"),
        pytest.param({}, None, id="empty-dict"),
    ],
)
def test_an_assignment_to_one_link_leaves_the_other(
    test_domain, link, other, kept, value, expected
):
    test_domain.register(Consignment)
    test_domain.register(Parcel)
    test_domain.init(traverse=False)
    parcel = Parcel(label="p", sent_in=7, returned_in=8)

    setattr(parcel, link, value)

    held = getattr(parcel, link)
    assert (type(held), held) == (type(expected), expected)
    assert getattr(parcel, other) == kept


def test_an_apply_method_links_a_child_to_a_parent_with_the_identifier_zero(
    test_domain,
):
    for element in (Ledger, Entry, LedgerOpened, EntryAdded):
        test_domain.register(element)
    test_domain.init(traverse=False)
    ledger = Ledger._create_new(id=0)
    ledger.raise_(LedgerOpened(ledger_id=0))
    ledger.raise_(EntryAdded(label="first"))
    repo = test_domain.repository_for(Ledger)
    repo.add(ledger)

    loaded = repo.get(0)

    assert [entry.label for entry in loaded.entries] == ["first"]
    assert loaded.entries[0].ledger_id == 0
