"""A Unit of Work commits and rolls back only under the domain context it started in.

Under another domain's context, ``commit()`` and ``rollback()`` raise
``TransactionError`` before any step runs. Nothing lands in either domain, and
the Unit of Work stays in progress, so the caller can finish it under its own
domain's context.
"""

import dataclasses
from typing import Any

import pytest

from protean import Aggregate, Domain, Event, EventHandler
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import field
from protean.utils.globals import _uow_context_stack
from protean.utils.mixins import handle


@dataclasses.dataclass
class Built:
    domain: Domain
    user_cls: type
    renamed_cls: type
    handled: list[str] = dataclasses.field(default_factory=list)


def _build(
    name: str,
    *,
    event_sourced: bool = False,
    outbox: bool = False,
    sync: bool = False,
) -> Built:
    domain = Domain(name=name)
    domain.config["outbox"]["enabled"] = outbox
    if outbox:
        domain.config["server"]["default_subscription_type"] = "stream"
    domain.config["event_processing"] = "sync" if sync else "async"
    handled: list[str] = []

    class Renamed(Event, domain=domain, part_of="User"):
        user_id: str | None = None
        name: str | None = field(max_length=50, default=None)

    class User(Aggregate, domain=domain, event_sourced=event_sourced):
        name: str | None = field(max_length=50, default=None)

        def rename(self, new_name: str) -> None:
            if not event_sourced:
                self.name = new_name
            self.raise_(Renamed(user_id=self.id, name=new_name))

        @apply
        def renamed(self, event: Renamed) -> None:
            self.id = event.user_id
            self.name = event.name

    class RenamedHandler(EventHandler, domain=domain, part_of=User):
        @handle(Renamed)
        def record(self, event: Renamed) -> None:
            handled.append(event.name)

    domain.init(traverse=False)
    return Built(domain, User, Renamed, handled)


@pytest.fixture
def make_pair():
    built: list[Built] = []

    def make(**options: Any) -> tuple[Built, Built]:
        pair = (_build("DomainA", **options), _build("DomainB", **options))
        built.extend(pair)
        return pair

    yield make

    # A failed test can leave its Unit of Work on the stack.
    while _uow_context_stack.top is not None:
        _uow_context_stack.pop()
    for item in built:
        item.domain.close()


def _start_with_renamed_user(a: Built, user_id: str = "u1") -> UnitOfWork:
    """Start a Unit of Work under A's context and add a user that raised one event."""
    uow = UnitOfWork()
    uow.start()
    user = a.user_cls(id=user_id, name="x")
    if a.user_cls.meta_.is_event_sourced:
        # An event-sourced aggregate needs a first event to have a stream.
        user.rename("x")
    user.rename("y")
    a.domain.repository_for(a.user_cls).add(user)
    return uow


def _commit_under(uow: UnitOfWork, other: Built) -> TransactionError:
    with other.domain.domain_context():
        with pytest.raises(TransactionError) as exc_info:
            uow.commit()
    return exc_info.value


def _user_row(built: Built, user_id: str = "u1") -> Any:
    """Return the committed row, read past any Unit of Work still open."""
    database = built.domain.databases["default"]
    return database._adapter._databases[built.user_cls.meta_.schema_name].get(user_id)


def _stored_events(
    built: Built, store: Built | None = None, user_id: str = "u1"
) -> list[Any]:
    """Read ``built``'s user stream from ``store``'s event store, by default its own."""
    store = store or built
    stream = f"{built.user_cls.meta_.stream_category}-{user_id}"
    with store.domain.domain_context():
        return list(store.domain.event_store.read(stream))


def _outbox_rows(built: Built) -> list[Any]:
    """Return every committed outbox row, read past any Unit of Work still open."""
    database = built.domain.databases["default"]
    schema_name = built.domain._get_outbox_repo("default")._dao.schema_name
    return list(database._adapter._databases[schema_name].values())


def _broker_messages(built: Built, stream: str) -> list[Any]:
    return list(built.domain.brokers["default"]._adapter._messages[stream])


@pytest.mark.no_test_domain
class TestCommitUnderAnotherDomain:
    def test_raises_and_names_both_domains(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            error = _commit_under(uow, b)

            assert "'DomainA'" in str(error)
            assert "'DomainB'" in str(error)
            assert "started in" in str(error)
            assert uow.in_progress is True
            assert _uow_context_stack.top is uow
            uow.rollback()

    def test_domains_sharing_a_name_still_raise(self):
        a = _build("Same")
        b = _build("Same")
        try:
            with a.domain.domain_context():
                uow = _start_with_renamed_user(a)
                _commit_under(uow, b)
                assert uow.in_progress is True
                uow.rollback()
        finally:
            a.domain.close()
            b.domain.close()

    def test_no_database_holds_the_user(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            _commit_under(uow, b)

            assert _user_row(a) is None
            assert _user_row(b) is None
            uow.rollback()

    def test_no_event_store_holds_the_event(self, make_pair):
        a, b = make_pair(event_sourced=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            _commit_under(uow, b)

            assert _stored_events(a) == []
            assert _stored_events(a, store=b) == []
            uow.rollback()

    def test_no_outbox_holds_a_row(self, make_pair):
        a, b = make_pair(outbox=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            _commit_under(uow, b)

            assert _outbox_rows(a) == []
            assert _outbox_rows(b) == []
            uow.rollback()

    def test_no_broker_receives_the_message(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            a.domain.brokers["default"].publish("s1", {"n": 1})
            _commit_under(uow, b)

            assert _broker_messages(a, "s1") == []
            assert _broker_messages(b, "s1") == []
            uow.rollback()

    def test_sync_handler_runs_once_on_the_commit_under_own_context(self, make_pair):
        a, b = make_pair(sync=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            _commit_under(uow, b)

            assert a.handled == []
            assert b.handled == []

            uow.commit()

        assert a.handled == ["y"]
        assert b.handled == []

    def test_commit_under_own_context_succeeds_after_the_raise(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            _commit_under(uow, b)

            assert _uow_context_stack.top is uow
            uow.commit()

            assert uow.in_progress is False
            assert _uow_context_stack.top is None

        assert _user_row(a)["name"] == "y"
        assert _user_row(b) is None


@pytest.mark.no_test_domain
class TestRollbackUnderAnotherDomain:
    def test_raises_and_rollback_under_own_context_succeeds(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            with b.domain.domain_context():
                with pytest.raises(TransactionError) as exc_info:
                    uow.rollback()

            assert "'DomainA'" in str(exc_info.value)
            assert "'DomainB'" in str(exc_info.value)
            assert uow.in_progress is True
            assert _uow_context_stack.top is uow

            uow.rollback()

            assert uow.in_progress is False
            assert _uow_context_stack.top is None

        assert _user_row(a) is None


@pytest.mark.no_test_domain
class TestContextManagerExit:
    def test_another_context_pushed_and_popped_inside_the_block_commits(
        self, make_pair
    ):
        a, b = make_pair()
        with a.domain.domain_context():
            with UnitOfWork():
                with b.domain.domain_context():
                    pass
                user = a.user_cls(id="u1", name="x")
                user.rename("y")
                a.domain.repository_for(a.user_cls).add(user)

        assert _user_row(a)["name"] == "y"
        assert _user_row(b) is None

    def test_block_ending_under_another_context_raises_and_stays_in_progress(
        self, make_pair
    ):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = UnitOfWork()
            b_context = b.domain.domain_context()
            with pytest.raises(TransactionError, match="'DomainB'"):
                with uow:
                    user = a.user_cls(id="u1", name="x")
                    a.domain.repository_for(a.user_cls).add(user)
                    b_context.push()

            try:
                assert uow.in_progress is True
                assert _uow_context_stack.top is uow
            finally:
                b_context.pop()
            uow.rollback()

        assert _user_row(a) is None
        assert _user_row(b) is None

    def test_block_raising_under_another_context_chains_the_exception(self, make_pair):
        a, b = make_pair()
        with a.domain.domain_context():
            uow = UnitOfWork()
            b_context = b.domain.domain_context()
            with pytest.raises(TransactionError) as exc_info:
                with uow:
                    b_context.push()
                    raise ValueError("boom")

            try:
                assert isinstance(exc_info.value.__context__, ValueError)
                assert uow.in_progress is True
                assert _uow_context_stack.top is uow
            finally:
                b_context.pop()
            uow.rollback()


@pytest.mark.no_test_domain
class TestUnderOwnContext:
    def test_commit_stores_the_row_and_the_event_and_runs_the_handler(self, make_pair):
        a, b = make_pair(sync=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            uow.commit()

        assert _user_row(a)["name"] == "y"
        assert [e.data["name"] for e in _stored_events(a)] == ["y"]
        assert a.handled == ["y"]
        assert b.handled == []

    def test_event_sourced_commit_stores_the_events(self, make_pair):
        a, b = make_pair(event_sourced=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            uow.commit()

        assert [e.data["name"] for e in _stored_events(a)] == ["x", "y"]
        assert _stored_events(a, store=b) == []

    def test_outbox_commit_writes_the_row(self, make_pair):
        a, b = make_pair(outbox=True)
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            uow.commit()

        assert [row["type"] for row in _outbox_rows(a)] == [a.renamed_cls.__type__]
        assert _outbox_rows(b) == []

    def test_rollback_discards_the_row(self, make_pair):
        a, _ = make_pair()
        with a.domain.domain_context():
            uow = _start_with_renamed_user(a)
            uow.rollback()

        assert _user_row(a) is None

    def test_commit_with_no_domain_context_active_keeps_its_behaviour(self, make_pair):
        a, _ = make_pair()
        context = a.domain.domain_context()
        context.push()
        uow = _start_with_renamed_user(a)
        context.pop()
        with pytest.raises(AttributeError, match="No active domain context"):
            uow.commit()

        assert uow.in_progress is True
