"""The repository sets a DB-assigned auto-increment value on the instance passed to ``add()``.

The memory provider sets the value when it inserts the row. A relational
database sets the value on flush. An outer ``UnitOfWork`` defers that flush to
commit, after ``add()`` returns. The DAO therefore flushes in ``save()`` and
``create()`` while an auto-increment field is still unset. The tests run on
every provider with real or simulated transactions. Only the SQLite, PostgreSQL
and MSSQL runs fail when that flush is missing.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Auto, String
from protean.port.database import DatabaseCapabilities


class Ticket(BaseAggregate):
    ticket_no = Auto(increment=True, identifier=True)
    subject = String(required=True)


class AliasTicket(BaseAggregate):
    """A ticket whose auto-increment identifier is stored under another column name."""

    ticket_no = Auto(increment=True, identifier=True, referenced_as="tno")
    subject = String(required=True)


class Memo(BaseAggregate):
    """A memo with no auto-increment field, so its identifier is a client-side UUID."""

    body = String(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Ticket)
    test_domain.register(AliasTicket)
    test_domain.register(Memo)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestAutoIncrementReflection:
    def test_standalone_add_reflects_identifier_onto_original_instance(
        self, test_domain
    ):
        ticket = Ticket(subject="standalone")
        assert ticket.ticket_no is None

        test_domain.repository_for(Ticket).add(ticket)

        assert ticket.ticket_no is not None
        assert test_domain.repository_for(Ticket).get(ticket.ticket_no).subject == (
            "standalone"
        )

    def test_add_within_unit_of_work_reflects_identifier_onto_original_instance(
        self, test_domain
    ):
        ticket = Ticket(subject="in-uow")
        assert ticket.ticket_no is None

        with UnitOfWork():
            test_domain.repository_for(Ticket).add(ticket)

        assert ticket.ticket_no is not None
        assert test_domain.repository_for(Ticket).get(ticket.ticket_no).subject == (
            "in-uow"
        )

    def test_reflected_identifiers_are_monotonic(self, test_domain):
        repo = test_domain.repository_for(Ticket)

        first = Ticket(subject="first")
        repo.add(first)

        second = Ticket(subject="second")
        with UnitOfWork():
            repo.add(second)

        assert first.ticket_no is not None
        assert second.ticket_no is not None
        assert second.ticket_no > first.ticket_no
        # Each value finds its own record. A constant or an in-memory counter
        # would fail this check.
        assert repo.get(first.ticket_no).subject == "first"
        assert repo.get(second.ticket_no).subject == "second"

    def test_dao_create_within_unit_of_work_reflects_identifier(self, test_domain):
        # ``dao.create()`` does not go through ``save()``, so it needs its own
        # check. Inside a UnitOfWork, its flush would otherwise wait for commit.
        dao = test_domain.repository_for(Ticket)._dao

        with UnitOfWork():
            created = dao.create(subject="via create in uow")

        assert created.ticket_no is not None
        assert test_domain.repository_for(Ticket).get(created.ticket_no).subject == (
            "via create in uow"
        )

    def test_standalone_dao_save_reflects_identifier(self, test_domain):
        # With no active UnitOfWork, ``dao.save()`` gets the value from its own
        # commit and needs no forced flush.
        ticket = Ticket(subject="standalone dao.save")
        assert ticket.ticket_no is None

        test_domain.repository_for(Ticket)._dao.save(ticket)

        assert ticket.ticket_no is not None
        assert test_domain.repository_for(Ticket).get(ticket.ticket_no).subject == (
            "standalone dao.save"
        )

    def test_standalone_dao_create_reflects_identifier(self, test_domain):
        created = test_domain.repository_for(Ticket)._dao.create(
            subject="standalone create"
        )

        assert created.ticket_no is not None
        assert test_domain.repository_for(Ticket).get(created.ticket_no).subject == (
            "standalone create"
        )

    def test_caller_supplied_auto_value_is_not_overwritten(self, test_domain):
        ticket = Ticket(ticket_no=4242, subject="preset")
        assert ticket.ticket_no == 4242

        with UnitOfWork():
            test_domain.repository_for(Ticket).add(ticket)

        assert ticket.ticket_no == 4242
        assert test_domain.repository_for(Ticket).get(4242).subject == "preset"

    def test_no_flush_forced_without_a_pending_auto_field(
        self, test_domain, monkeypatch
    ):
        provider = test_domain.repository_for(Memo)._dao.provider._adapter
        flush_calls = {"count": 0}
        original_flush = type(provider).flush

        def counting_flush(self, session):
            flush_calls["count"] += 1
            return original_flush(self, session)

        monkeypatch.setattr(type(provider), "flush", counting_flush)

        with UnitOfWork():
            test_domain.repository_for(Memo).add(Memo(body="no auto here"))
            # The count is read here, before the commit. The commit flushes every
            # session.
            assert flush_calls["count"] == 0


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestAliasedAutoIncrementReflection:
    """Run on relational providers only.

    The database assigns the aliased primary key on flush. The SQLAlchemy model
    exposes the key under its ``referenced_as`` name. The memory provider stores
    an aliased identifier another way.
    """

    def test_referenced_as_identifier_reflected_and_resolves(self, test_domain):
        ticket = AliasTicket(subject="aliased")
        assert ticket.ticket_no is None

        # The SQLAlchemy model raises ``AttributeError`` for the field name.
        # Reflection reads the generated value by the ``referenced_as`` name.

        with UnitOfWork():
            test_domain.repository_for(AliasTicket).add(ticket)

        assert ticket.ticket_no is not None
        assert test_domain.repository_for(AliasTicket).get(
            ticket.ticket_no
        ).subject == ("aliased")
