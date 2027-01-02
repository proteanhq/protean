"""A save through ``outside_uow()`` stays out of the active Unit of Work.

The Unit of Work keeps tracking the instance it loaded, and it does not store
the events of an aggregate saved that way.
"""

import pytest

from protean import Aggregate, Event
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import field


class Renamed(Event, part_of="Acct"):
    acct_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Acct(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def rename(self, name: str) -> None:
        self.name = name
        self.raise_(Renamed(acct_id=self.id, name=name))


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["outbox"]["enabled"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"
    test_domain.register(Acct)
    test_domain.register(Renamed)
    test_domain.init(traverse=False)


@pytest.fixture
def acct(test_domain) -> Acct:
    acct = Acct(name="first")
    test_domain.repository_for(Acct).add(acct)
    return acct


def _stored_ids(test_domain, acct_id: str) -> list[str]:
    stream = f"{Acct.meta_.stream_category}-{acct_id}"
    return [message.data["acct_id"] for message in test_domain.event_store.read(stream)]


def _outbox_ids(test_domain) -> list[str]:
    rows = test_domain._get_outbox_repo("default").find_unprocessed()
    return [row.data["acct_id"] for row in rows if row.type == Renamed.__type__]


def _rename_outside(test_domain, acct_id: str, name: str) -> Acct:
    dao = test_domain.repository_for(Acct)._dao.outside_uow()
    copy = dao.get(acct_id)
    copy.rename(name)
    dao.save(copy)
    return copy


class TestTheTrackedInstanceStays:
    def test_a_save_outside_does_not_replace_the_tracked_instance(
        self, test_domain, acct
    ):
        with UnitOfWork() as uow:
            repo = test_domain.repository_for(Acct)
            tracked = repo.get(acct.id)
            copy = _rename_outside(test_domain, acct.id, "outside")

            assert repo.get(acct.id) is tracked
            assert copy is not tracked
            assert [item for _, item in uow._items_to_commit()] == []

    def test_a_save_outside_after_add_fails_the_commit_on_its_version(
        self, test_domain, acct
    ):
        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                repo = test_domain.repository_for(Acct)
                tracked = repo.get(acct.id)
                tracked.rename("inside")
                repo.add(tracked)
                _rename_outside(test_domain, acct.id, "outside")

                assert repo.get(acct.id) is tracked

        assert test_domain.repository_for(Acct).get(acct.id).name == "outside"
        assert _stored_ids(test_domain, acct.id) == []
        assert _outbox_ids(test_domain) == []


class TestTheEventsOfASaveOutsideAreNotStored:
    def test_the_row_is_written_and_its_event_is_not_stored(self, test_domain, acct):
        with UnitOfWork():
            test_domain.repository_for(Acct).get(acct.id)
            _rename_outside(test_domain, acct.id, "outside")

        assert test_domain.repository_for(Acct).get(acct.id).name == "outside"
        assert _stored_ids(test_domain, acct.id) == []
        assert _outbox_ids(test_domain) == []

    def test_only_the_added_aggregate_has_its_event_stored(self, test_domain, acct):
        other = Acct(name="other")
        test_domain.repository_for(Acct).add(other)

        with UnitOfWork():
            repo = test_domain.repository_for(Acct)
            tracked = repo.get(acct.id)
            tracked.rename("inside")
            repo.add(tracked)
            _rename_outside(test_domain, other.id, "outside")

        assert _stored_ids(test_domain, acct.id) == [acct.id]
        assert _stored_ids(test_domain, other.id) == []
        assert _outbox_ids(test_domain) == [acct.id]
        assert test_domain.repository_for(Acct).get(other.id).name == "outside"


def test_a_create_outside_is_not_tracked(test_domain):
    with UnitOfWork() as uow:
        created = (
            test_domain.repository_for(Acct)._dao.outside_uow().create(name="made")
        )

        assert uow._tracked_instance(Acct, created.id) is None

    assert test_domain.repository_for(Acct).get(created.id).name == "made"


def test_a_create_inside_is_tracked(test_domain):
    with UnitOfWork() as uow:
        created = test_domain.repository_for(Acct)._dao.create(name="made")

        assert uow._tracked_instance(Acct, created.id) is created
