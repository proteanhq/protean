import threading
from contextlib import nullcontext, suppress
from types import SimpleNamespace

import pytest

from protean import Aggregate
from protean.adapters.database.elasticsearch import ElasticsearchDAO, ESDatabase
from protean.adapters.database.memory import DictDAO, MemoryDatabase, MemorySession
from protean.adapters.database.sqlalchemy import (
    SADAO,
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
)
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.infra.dao import DAO, portable_claim, portable_delete_top
from protean.port.dao import DAOPort, HoldBack, NativeClaimPort
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Task(Aggregate):
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    seq: int = 0


@pytest.fixture(autouse=True)
def setup(test_domain):
    test_domain.register(Task)
    test_domain.init(traverse=False)


class BareDAO(DAOPort):
    """An adapter DAO that subclasses none of the optional ports.

    The tests never call its storage methods.
    """

    def __init__(self, provider, entity_cls, database_model_cls):
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = entity_cls.meta_.schema_name


# ABCMeta sets the abstract set when it builds the class, so clear it after.
BareDAO.__abstractmethods__ = frozenset()


class NativeOnlyDAO(BareDAO, NativeClaimPort):
    """An adapter DAO that subclasses only :class:`NativeClaimPort` and records each ``claim`` call."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.claims: list[tuple] = []

    def claim(
        self, session, criteria, claim_fields, limit, order_by=(), hold_back=None
    ):
        self.claims.append(
            (session, criteria, claim_fields, limit, order_by, hold_back)
        )
        return []


NativeOnlyDAO.__abstractmethods__ = frozenset()


def _stub_provider(flags: DatabaseCapabilities) -> SimpleNamespace:
    return SimpleNamespace(name="stub", capabilities=flags)


def _service(test_domain, adapter_cls, flags: DatabaseCapabilities) -> DAO:
    provider = _stub_provider(flags)
    model_cls = test_domain.repository_for(Task)._dao.database_model_cls
    return DAO(test_domain, provider, adapter_cls(provider, Task, model_cls))


HOLD_BY_KEY = HoldBack(
    group_by=("key",),
    applies=Q(key__isnull=False),
    holds=Q(status__in=["ready", "claimed"]),
    order=("seq",),
    lane_of=lambda row: None if row.key is None else 0,
)


class TestMissingPortRaises:
    @pytest.mark.parametrize(
        ("flag", "port_name"),
        [
            (DatabaseCapabilities.RAW_QUERIES, "RawQueryDAOPort"),
            (DatabaseCapabilities.NATIVE_CLAIM, "NativeClaimPort"),
            (DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES, "ClaimCandidatesPort"),
            (DatabaseCapabilities.BOUNDED_DELETE, "BoundedDeletePort"),
            (DatabaseCapabilities.INSERT_IF_ABSENT, "InsertIfAbsentPort"),
        ],
    )
    def test_a_flag_without_its_port(self, test_domain, flag, port_name):
        with pytest.raises(ConfigurationError) as exc:
            _service(test_domain, BareDAO, flag)

        assert str(exc.value) == (
            f"Provider `stub` declares `{flag.name}`, but DAO class `BareDAO` "
            f"does not subclass `{port_name}`"
        )

    def test_the_first_repository_use_raises(self, test_domain):
        repo = test_domain.repository_for(Task)
        provider = repo._provider
        flags = DatabaseCapabilities.NATIVE_CLAIM
        adapter = BareDAO(provider, Task, repo._database_model)
        stub_provider = SimpleNamespace(
            name=provider.name,
            capabilities=flags,
            _dao_for=lambda entity_cls, model_cls: adapter,
        )
        repo._provider = stub_provider

        with pytest.raises(ConfigurationError) as exc:
            repo._dao

        assert "NATIVE_CLAIM" in str(exc.value)
        assert "BareDAO" in str(exc.value)

    def test_one_missing_port_among_declared_flags(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:
            _service(
                test_domain,
                NativeOnlyDAO,
                DatabaseCapabilities.NATIVE_CLAIM
                | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES,
            )

        assert "FILTERED_CLAIM_CANDIDATES" in str(exc.value)
        assert "NativeOnlyDAO" in str(exc.value)
        assert "ClaimCandidatesPort" in str(exc.value)

    def test_no_flags_builds_without_any_port(self, test_domain):
        dao = _service(test_domain, BareDAO, DatabaseCapabilities(0))

        assert isinstance(dao._adapter, BareDAO)

    def test_a_port_without_its_flag_builds(self, test_domain):
        dao = _service(test_domain, NativeOnlyDAO, DatabaseCapabilities(0))

        assert isinstance(dao._adapter, NativeOnlyDAO)

    @pytest.mark.parametrize(
        ("provider_cls", "adapter_cls"),
        [
            (MemoryDatabase, DictDAO),
            (PostgresqlDatabase, SADAO),
            (SqliteDatabase, SADAO),
            (MssqlDatabase, SADAO),
            (MysqlDatabase, SADAO),
            (ESDatabase, ElasticsearchDAO),
        ],
    )
    def test_each_built_in_adapter_has_the_ports_of_its_flags(
        self, test_domain, provider_cls, adapter_cls
    ):
        # ``capabilities`` reads no instance state, so an uninitialized
        # provider and adapter are enough, and no database is reached.
        provider = object.__new__(provider_cls)
        provider.name = provider_cls.__name__
        adapter = object.__new__(adapter_cls)
        adapter.entity_cls = Task
        adapter.database_model_cls = None
        adapter.schema_name = Task.meta_.schema_name

        dao = DAO(test_domain, provider, adapter)

        assert dao._adapter is adapter

    def test_a_non_positive_limit_returns_before_dispatch(self, test_domain):
        dao = _service(test_domain, NativeOnlyDAO, DatabaseCapabilities.NATIVE_CLAIM)

        assert dao.claim(Q(), {"status": "claimed"}, limit=0) == []
        assert dao._adapter.claims == []

    def test_a_native_claim_reaches_the_adapter(self, test_domain):
        dao = _service(test_domain, NativeOnlyDAO, DatabaseCapabilities.NATIVE_CLAIM)
        session = SimpleNamespace(close=lambda: None)
        dao.provider._new_session = lambda: session
        dao.provider._commit = lambda session: None

        assert dao.claim(Q(status="ready"), {"status": "claimed"}, limit=2) == []
        assert dao._adapter.claims == [
            (session, Q(status="ready"), {"status": "claimed"}, 2, (), None)
        ]

    def test_a_native_claim_with_no_savepoint_runs_as_is_in_a_unit_of_work(
        self, test_domain
    ):
        repo = test_domain.repository_for(Task)
        task = Task(status="ready")
        repo.add(task)
        dao = _service(test_domain, NativeOnlyDAO, DatabaseCapabilities.NATIVE_CLAIM)
        dao.provider.name = "default"

        with UnitOfWork() as uow:
            repo.get(task.id)
            session = uow.get_session("default")

            assert dao.claim(Q(status="ready"), {"status": "claimed"}, limit=2) == []

        [(claim_session, *arguments)] = dao._adapter.claims
        assert claim_session is session
        assert arguments == [Q(status="ready"), {"status": "claimed"}, 2, (), None]


class TestPortableClaimOrder:
    def test_a_bare_string_order_is_one_key(self, test_domain):
        repo = test_domain.repository_for(Task)
        for seq in (1, 3, 2):
            repo.add(Task(status="ready", seq=seq))

        rows = portable_claim(
            repo._dao, Q(status="ready"), {"status": "claimed"}, 1, "-seq"
        )

        assert [row.seq for row in rows] == [3]


class TestClaimLock:
    def test_the_port_default_claim_lock_is_a_null_context(self, test_domain):
        adapter = BareDAO(_stub_provider(DatabaseCapabilities(0)), Task, None)

        assert isinstance(adapter.claim_lock(), nullcontext)

    def test_memory_claim_lock_is_the_session_lock(self, test_domain):
        adapter = test_domain.repository_for(Task)._dao._adapter
        assert isinstance(adapter, DictDAO)
        provider = adapter.provider

        assert adapter.claim_lock() is provider._locks[provider.name]
        assert adapter.claim_lock() is provider.new_session()._db["lock"]

    def test_memory_claims_do_not_overlap(self, test_domain, monkeypatch):
        test_domain.repository_for(Task).add(Task(status="ready"))
        # Each thread waits briefly for the other between the read and the write
        # of its guarded update. ``claim_lock`` blocks the second thread until the
        # first commits. Only one thread therefore claims the row.
        meet = threading.Barrier(2, timeout=0.5)
        write = MemorySession.write

        def write_after_meeting(self, *args, **kwargs):
            with suppress(threading.BrokenBarrierError):
                meet.wait()
            return write(self, *args, **kwargs)

        monkeypatch.setattr(MemorySession, "write", write_after_meeting)
        start = threading.Barrier(2, timeout=10)
        claimed: dict[int, list[str]] = {}

        def worker(idx: int) -> None:
            with test_domain.domain_context():
                dao = test_domain.repository_for(Task)._dao
                start.wait()
                rows = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=1)
                claimed[idx] = [row.id for row in rows]

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        assert not any(thread.is_alive() for thread in threads)

        assert sorted(len(ids) for ids in claimed.values()) == [0, 1]

    def test_a_claim_waits_for_a_memory_update_all(self, test_domain, monkeypatch):
        test_domain.repository_for(Task).add(Task(status="ready"))
        meet = threading.Barrier(2, timeout=0.5)
        updating = threading.Event()
        write = MemorySession.write

        def write_after_meeting(self, *args, **kwargs):
            if threading.current_thread().name == "updater":
                updating.set()
            with suppress(threading.BrokenBarrierError):
                meet.wait()
            return write(self, *args, **kwargs)

        monkeypatch.setattr(MemorySession, "write", write_after_meeting)
        results: dict[str, object] = {}

        def updater() -> None:
            with test_domain.domain_context():
                dao = test_domain.repository_for(Task)._dao
                results["updated"] = dao.update_all(
                    Q(status="ready"), {"status": "done"}
                )

        def claimer() -> None:
            assert updating.wait(timeout=5)
            with test_domain.domain_context():
                dao = test_domain.repository_for(Task)._dao
                rows = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=1)
                results["claimed"] = [row.id for row in rows]

        threads = [
            threading.Thread(target=updater, name="updater", daemon=True),
            threading.Thread(target=claimer, name="claimer", daemon=True),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads)

        assert results["updated"] == 1
        # ``update_all`` holds ``claim_lock`` from its match to its commit. A
        # claim that starts during the write therefore sees the written row.
        assert results["claimed"] == []
        [stored] = test_domain.repository_for(Task)._dao.query.all().items
        assert stored.status == "done"

    def test_a_claim_takes_a_non_reentrant_claim_lock_once(
        self, test_domain, monkeypatch
    ):
        repo = test_domain.repository_for(Task)
        repo.add(Task(status="ready", seq=1))
        repo.add(Task(status="ready", seq=2))
        third = repo.add(Task(status="other", seq=3))
        lock = threading.Lock()
        calls: list[None] = []

        def claim_lock(self):
            calls.append(None)
            return lock

        # The portable claim's guarded writes do not take ``claim_lock`` again,
        # so a custom adapter's plain ``threading.Lock`` does not deadlock.
        monkeypatch.setattr(DictDAO, "claim_lock", claim_lock)
        results: dict[str, object] = {}

        def run() -> None:
            with test_domain.domain_context():
                dao = test_domain.repository_for(Task)._dao
                rows = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=2)
                results["claimed"] = sorted(row.seq for row in rows)
                results["updated"] = dao.update_all(Q(id=third.id), {"status": "done"})

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(timeout=5)
        assert not thread.is_alive()

        assert results["claimed"] == [1, 2]
        assert len(calls) == 2
        assert results["updated"] == 1

    @staticmethod
    def _record_claim_locks(monkeypatch) -> list[None]:
        calls: list[None] = []

        def claim_lock(self):
            calls.append(None)
            return nullcontext()

        monkeypatch.setattr(DictDAO, "claim_lock", claim_lock)
        return calls

    def test_a_portable_bounded_delete_takes_the_claim_lock(
        self, test_domain, monkeypatch
    ):
        repo = test_domain.repository_for(Task)
        repo.add(Task(status="ready", seq=1))
        repo.add(Task(status="ready", seq=2))
        calls = self._record_claim_locks(monkeypatch)

        assert portable_delete_top(repo._dao, Q(status="ready"), 1) == 1
        assert len(calls) == 1

    def test_a_portable_save_if_absent_takes_no_claim_lock(
        self, test_domain, monkeypatch
    ):
        monkeypatch.setattr(
            MemoryDatabase,
            "capabilities",
            property(lambda self: DatabaseCapabilities.IN_MEMORY),
        )
        dao = test_domain.repository_for(Task)._dao
        calls = self._record_claim_locks(monkeypatch)

        assert dao.save_if_absent(Task(status="ready")) is not None
        assert calls == []

    def test_an_insert_if_absent_write_takes_the_claim_lock(
        self, test_domain, monkeypatch
    ):
        dao = test_domain.repository_for(Task)._dao
        assert DatabaseCapabilities.INSERT_IF_ABSENT in dao.provider.capabilities
        calls = self._record_claim_locks(monkeypatch)

        assert dao.save_if_absent(Task(status="ready")) is not None
        assert len(calls) == 1
