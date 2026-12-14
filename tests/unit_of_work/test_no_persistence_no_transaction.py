"""A handler invocation that touches no repository opens no transaction.

Under the decision that handlers persist or call out (ADR-0031), a handler that
calls an external system does it from a method of its own. That call costs only
wall-clock time because the method opens no session. The Unit of Work opens
nothing in ``start()``. The first repository access opens the session. On SQLAlchemy, that
session issues the real ``BEGIN``. An eager session in the start path would make
every such handler hold a pooled connection for the length of its external call.
No other test in the suite would catch that.

The contract covers repository access during the invocation, whatever the
handler body does. An ``idempotent=True`` handler reads its marker before the body
runs. That read opens a session even when the body touches no repository.

A sql event store that shares the ``default`` database amends this. A method
that sends a command asynchronously reaches no repository, so its body still
runs with no session. The store holds the command and writes it in the Unit of
Work's transaction. The method therefore opens its transaction at commit, after
its body returns.
"""

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Identifier, String
from protean.utils.globals import _uow_context_stack, current_domain
from protean.utils.mixins import handle
from tests.shared import provider_adapter

observed: dict[str, list[str]] = {}
# The pooled connections checked out while a handler body runs.
checked_out: list[int] = []

_built_domains: list[Domain] = []


def _new_domain(*args, **kwargs) -> Domain:
    """Return a new domain that ``_close_built_domains`` closes after the test."""
    domain = Domain(*args, **kwargs)
    _built_domains.append(domain)
    return domain


@pytest.fixture(autouse=True)
def _close_built_domains():
    """Close each domain a test left open, so the next test can register its classes."""
    yield
    while _built_domains:
        domain = _built_domains.pop()
        if not domain._closed:
            domain.close()


def _record(label: str) -> None:
    """Record the sessions open on the active Unit of Work.

    The assertion fails when no Unit of Work ran. An empty session list then means a
    Unit of Work was open with no session.
    """
    top = _uow_context_stack.top
    assert top is not None, "expected a wrapping UnitOfWork"
    observed[label] = list(top._sessions)


class Order(BaseAggregate):
    name: String()


class Placed(BaseEvent):
    order_id: Identifier()


class Ship(BaseCommand):
    order_id: Identifier()


class Reactions(BaseEventHandler):
    @handle(Placed)
    def calls_out(self, event: Placed) -> None:
        # Stands in for an HTTP call that touches no repository.
        _record("calls_out")

    @handle(Placed)
    def persists(self, event: Placed) -> None:
        repo = current_domain.repository_for(Order)
        repo.add(Order(name="o"))
        _record("persists")

    @handle(Placed)
    def sends(self, event: Placed) -> None:
        current_domain.process(Ship(order_id=event.order_id), asynchronous=True)
        _record("sends")
        pool = provider_adapter(current_domain, "default")._engine.pool
        checked_out.append(pool.checkedout())


@pytest.fixture(autouse=True)
def registered(test_domain):
    observed.clear()
    checked_out.clear()
    if test_domain is None:
        # The SQLite class carries `no_test_domain` and builds its own domain.
        return None
    test_domain.register(Order)
    test_domain.register(Placed, part_of=Order)
    test_domain.register(Ship, part_of=Order)
    test_domain.register(Reactions, part_of=Order)
    test_domain.init(traverse=False)
    return test_domain


class TestNoRepositoryAccessOpensNoTransaction:
    def test_a_handler_method_that_persists_nothing_opens_no_session(self):
        Reactions._dispatch_handlers([Reactions.calls_out], Placed(order_id="1"))

        assert observed["calls_out"] == []

    def test_a_handler_method_that_persists_does_open_one(self):
        # Without this test, the test above would also pass if sessions never opened.
        Reactions._dispatch_handlers([Reactions.persists], Placed(order_id="1"))

        assert observed["persists"] != []

    def test_the_unit_of_work_opens_nothing_on_entry(self):
        # An eager session would open in ``start()``.
        with UnitOfWork() as uow:
            assert uow._sessions == {}

    def test_a_session_appears_at_the_first_repository_access(self, test_domain):
        with UnitOfWork() as uow:
            assert uow._sessions == {}

            test_domain.repository_for(Order).add(Order(name="o"))

            assert uow._sessions != {}


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestTheGuaranteeHoldsOnSQLAlchemyToo:
    """The memory provider has no real transaction, so the guarantee needs a provider that issues ``BEGIN``."""

    @pytest.fixture
    def sqlite_domain(self, tmp_path):
        domain = _new_domain(name="NoTxnSqlite")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'notxn.db'}",
        }
        domain.register(Order)
        domain.register(Placed, part_of=Order)
        domain.init(traverse=False)
        with domain.domain_context():
            provider_adapter(domain, "default").create_schema()
            yield domain

    def test_no_pooled_connection_until_a_repository_is_touched(self, sqlite_domain):
        """The test reads the pool, because the changelog promises "holds no pooled connection".

        ``_initialize_session`` is the one place that checks a connection out.
        ``_sessions`` and the pool agree as long as that holds. A warm-up or health probe in
        ``start()`` would check a connection out and leave ``_sessions`` empty.
        """
        pool = provider_adapter(sqlite_domain, "default")._engine.pool

        with UnitOfWork():
            assert pool.checkedout() == 0

            sqlite_domain.repository_for(Order).add(Order(name="o"))

            assert pool.checkedout() == 1


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestASharedSqlEventStoreOpensTheTransactionAtCommit:
    @pytest.fixture
    def shared_domain(self, tmp_path):
        domain = _new_domain(name="NoTxnShared")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'shared.db'}",
        }
        domain.config["event_store"] = {"provider": "sql"}
        domain.config["command_processing"] = "async"
        domain.register(Order)
        domain.register(Placed, part_of=Order)
        domain.register(Ship, part_of=Order)
        domain.register(Reactions, part_of=Order)
        domain.init(traverse=False)
        with domain.domain_context():
            provider_adapter(domain, "default").create_schema()
            domain.event_store._require_adapter().create_schema()
            yield domain
            domain.event_store._require_adapter().close()
            provider_adapter(domain, "default").close()

    def test_the_body_runs_with_no_session_and_the_command_commits(self, shared_domain):
        Reactions._dispatch_handlers([Reactions.sends], Placed(order_id="1"))

        assert observed["sends"] == []
        assert checked_out == [0]
        store = shared_domain.event_store._require_adapter()
        types = [row["type"] for row in store.get_all_messages()]
        assert len(types) == 1
        assert types[0].endswith("Ship.v1")
