"""A Unit of Work saves an aggregate's events only once ``add()`` has saved it.

A read alone tracks the aggregate, but what is raised on it is not saved at
commit, for state-based and event-sourced aggregates alike.
"""

import logging

import pytest

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.fields import field
from protean.utils.mixins import handle


class Bumped(Event, part_of="Tally"):
    tally_id: str | None = None
    value: int | None = None


class Tally(Aggregate):
    name: str | None = field(max_length=50, default=None)
    value: int = 0

    def bump(self) -> None:
        self.value += 1
        self.raise_(Bumped(tally_id=self.id, value=self.value))


class Pinged(Event, part_of="Marker"):
    marker_id: str | None = None


class Marker(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def ping(self) -> None:
        self.raise_(Pinged(marker_id=self.id))


class Opened(Event, part_of="Ledger"):
    ledger_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Renamed(Event, part_of="Ledger"):
    ledger_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Ledger(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)

    @classmethod
    def open(cls, name: str) -> "Ledger":
        ledger = cls(name=name)
        ledger.raise_(Opened(ledger_id=ledger.id, name=name))
        return ledger

    def rename(self, name: str) -> None:
        self.raise_(Renamed(ledger_id=self.id, name=name))

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.ledger_id
        self.name = event.name

    @apply
    def renamed(self, event: Renamed) -> None:
        self.name = event.name


received: list[int] = []


class BumpedReceiver(EventHandler, part_of=Tally):
    @handle(Bumped)
    def record(self, event: Bumped) -> None:
        received.append(event.value)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["outbox"]["enabled"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"
    test_domain.register(Tally)
    test_domain.register(Bumped)
    test_domain.register(Marker)
    test_domain.register(Pinged)
    test_domain.register(Ledger)
    test_domain.register(Opened)
    test_domain.register(Renamed)
    test_domain.register(BumpedReceiver)
    received.clear()
    test_domain.init(traverse=False)


@pytest.fixture
def tally(test_domain) -> Tally:
    tally = Tally(name="t")
    test_domain.repository_for(Tally).add(tally)
    return tally


@pytest.fixture
def ledger(test_domain) -> Ledger:
    ledger = Ledger.open("first")
    test_domain.repository_for(Ledger).add(ledger)
    return ledger


def _stored_types(test_domain, aggregate: Aggregate) -> list[str]:
    stream = f"{type(aggregate).meta_.stream_category}-{aggregate.id}"
    return [
        message.metadata.headers.type
        for message in test_domain.event_store.read(stream)
    ]


def _outbox_types(test_domain) -> list[str]:
    rows = test_domain._get_outbox_repo("default").find_unprocessed()
    return sorted(row.type for row in rows)


def test_a_read_and_raise_without_add_saves_no_event(test_domain, tally, caplog):
    stored_before = _stored_types(test_domain, tally)
    outbox_before = _outbox_types(test_domain)

    with caplog.at_level(logging.DEBUG, logger="protean"):
        with UnitOfWork():
            found = test_domain.repository_for(Tally).get(tally.id)
            found.bump()

    assert Bumped.__type__ not in _stored_types(test_domain, tally)
    assert _stored_types(test_domain, tally) == stored_before
    assert _outbox_types(test_domain) == outbox_before
    assert test_domain.repository_for(Tally).get(tally.id).value == 0
    assert [
        record
        for record in caplog.records
        if record.name.startswith("protean") and record.levelno >= logging.WARNING
    ] == []


def test_a_read_and_raise_without_add_reaches_no_handler(test_domain, tally):
    with UnitOfWork():
        test_domain.repository_for(Tally).get(tally.id).bump()

    assert received == []


def test_a_read_and_raise_with_add_reaches_the_handler(test_domain, tally):
    with UnitOfWork():
        repo = test_domain.repository_for(Tally)
        found = repo.get(tally.id)
        found.bump()
        repo.add(found)

    assert received == [1]


def test_a_read_and_raise_with_add_saves_the_event_and_the_state(test_domain, tally):
    outbox_before = _outbox_types(test_domain)

    with UnitOfWork():
        repo = test_domain.repository_for(Tally)
        found = repo.get(tally.id)
        found.bump()
        repo.add(found)

    assert _stored_types(test_domain, tally).count(Bumped.__type__) == 1
    assert _outbox_types(test_domain) == sorted([*outbox_before, Bumped.__type__])
    assert test_domain.repository_for(Tally).get(tally.id).value == 1


def test_a_read_alone_saves_nothing(test_domain, tally):
    stored_before = _stored_types(test_domain, tally)
    outbox_before = _outbox_types(test_domain)

    with UnitOfWork():
        test_domain.repository_for(Tally).get(tally.id)

    assert _stored_types(test_domain, tally) == stored_before
    assert _outbox_types(test_domain) == outbox_before
    reloaded = test_domain.repository_for(Tally).get(tally.id)
    assert (reloaded.name, reloaded.value) == ("t", 0)


def test_a_second_change_saved_with_another_add_commits_both_events(test_domain, tally):
    with UnitOfWork():
        repo = test_domain.repository_for(Tally)
        found = repo.get(tally.id)
        found.bump()
        repo.add(found)
        found.bump()
        repo.add(found)

    assert _stored_types(test_domain, tally).count(Bumped.__type__) == 2
    assert test_domain.repository_for(Tally).get(tally.id).value == 2


def test_only_the_added_aggregate_commits_its_events(test_domain, tally, caplog):
    marker = Marker(name="m")
    test_domain.repository_for(Marker).add(marker)

    with caplog.at_level(logging.WARNING, logger="protean.core.unit_of_work"):
        with UnitOfWork():
            found_marker = test_domain.repository_for(Marker).get(marker.id)
            found_marker.ping()

            repo = test_domain.repository_for(Tally)
            found = repo.get(tally.id)
            found.bump()
            repo.add(found)

    assert _stored_types(test_domain, tally).count(Bumped.__type__) == 1
    assert Pinged.__type__ not in _stored_types(test_domain, marker)
    assert not any(
        "Multiple aggregate types" in record.getMessage() for record in caplog.records
    )


def test_an_add_inside_a_nested_unit_of_work_counts_at_the_outer_commit(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        found = repo.get(tally.id)
        found.bump()
        with UnitOfWork():
            repo.add(found)

    assert _stored_types(test_domain, tally).count(Bumped.__type__) == 1
    assert repo.get(tally.id).value == 1


def test_an_event_sourced_read_and_raise_without_add_saves_no_event(
    test_domain, ledger
):
    with UnitOfWork():
        found = test_domain.repository_for(Ledger).get(ledger.id)
        found.rename("second")

    assert _stored_types(test_domain, ledger) == [Opened.__type__]
    assert test_domain.repository_for(Ledger).get(ledger.id).name == "first"


def test_an_event_sourced_read_and_raise_with_add_saves_the_event(test_domain, ledger):
    with UnitOfWork():
        repo = test_domain.repository_for(Ledger)
        found = repo.get(ledger.id)
        found.rename("second")
        repo.add(found)

    assert _stored_types(test_domain, ledger) == [Opened.__type__, Renamed.__type__]
    assert test_domain.repository_for(Ledger).get(ledger.id).name == "second"
