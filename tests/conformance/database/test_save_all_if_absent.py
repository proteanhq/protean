"""A commit saves its outbox rows in one savepoint, and row by row when a key is taken."""

import logging
from contextlib import contextmanager

import pytest
from sqlalchemy.exc import IntegrityError

from protean.adapters.database.sqlalchemy import _OCC_TRACE_CREATED
from protean.core.aggregate import BaseAggregate, atomic_change
from protean.core.database_model import BaseDatabaseModel
from protean.core.event import BaseEvent
from protean.core.index import Index
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError
from protean.fields import Auto, Identifier, String
from protean.port.dao import InsertIfAbsentPort
from protean.port.database import DatabaseCapabilities
from protean.utils import occ_trace
from tests.shared import provider_adapter


class KeyedRow(BaseAggregate):
    key_a: String(max_length=50)
    key_b: String(max_length=50)
    note: String(max_length=50)


class RawKeyedRow(BaseAggregate):
    token: String(max_length=50)


class UniqueFieldKeyRow(BaseAggregate):
    email: String(max_length=50, unique=True)


class CountedRow(BaseAggregate):
    row_no = Auto(increment=True, identifier=True)
    code: String(max_length=50)


class Shipment(BaseAggregate):
    carrier = String()

    def dispatch(self) -> None:
        self.raise_(ShipmentDispatched(shipment_id=str(self.id), carrier=self.carrier))


class ShipmentDispatched(BaseEvent):
    shipment_id = Identifier(required=True)
    carrier = String()


def _raw_unique_token_indexes():
    # Only the database enforces this index, so a duplicate reaches the
    # database as an IntegrityError that no declared unique key explains.
    ddl = "CREATE UNIQUE INDEX ix_batch_raw_token ON batch_raw_keyed_row (token)"
    return [
        Index.from_sql(dialect, ddl)
        for dialect in ("postgresql", "sqlite", "mysql", "mariadb", "mssql")
    ]


class KeyedRowModel(BaseDatabaseModel):
    pass


class RawKeyedRowModel(BaseDatabaseModel):
    pass


class UniqueFieldKeyRowModel(BaseDatabaseModel):
    pass


class CountedRowModel(BaseDatabaseModel):
    pass


class ShipmentModel(BaseDatabaseModel):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["enable_outbox"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"
    test_domain.config["outbox"]["external_brokers"] = ["ext1", "ext2"]
    test_domain.config["brokers"]["ext1"] = {"provider": "inline"}
    test_domain.config["brokers"]["ext2"] = {"provider": "inline"}

    test_domain.register(KeyedRow, indexes=[Index("key_a", "key_b", unique=True)])
    test_domain.register(KeyedRowModel, part_of=KeyedRow, schema_name="batch_keyed_row")
    test_domain.register(RawKeyedRow)
    test_domain.register(
        RawKeyedRowModel,
        part_of=RawKeyedRow,
        schema_name="batch_raw_keyed_row",
        indexes=_raw_unique_token_indexes(),
    )
    test_domain.register(UniqueFieldKeyRow, indexes=[Index("email", unique=True)])
    test_domain.register(
        UniqueFieldKeyRowModel,
        part_of=UniqueFieldKeyRow,
        schema_name="batch_unique_field_row",
    )
    test_domain.register(CountedRow)
    test_domain.register(
        CountedRowModel, part_of=CountedRow, schema_name="batch_counted_row"
    )
    test_domain.register(Shipment)
    test_domain.register(ShipmentModel, part_of=Shipment, schema_name="batch_shipment")
    test_domain.register(ShipmentDispatched, part_of=Shipment, published=True)
    test_domain.init(traverse=False)


def _dao(test_domain, cls=KeyedRow):
    return test_domain.repository_for(cls)._dao


def _keys(test_domain):
    return sorted(
        (row.key_a, row.key_b, row.note) for row in _dao(test_domain).query.all().items
    )


@contextmanager
def _savepoints(test_domain):
    """Yield the list of savepoints the default database opens."""
    engine = getattr(provider_adapter(test_domain, "default"), "_engine", None)
    if engine is None:
        pytest.skip("only a SQL database runs SAVEPOINT statements")
    # SQLAlchemy is an optional extra, absent when only memory is tested.
    from sqlalchemy import event

    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, many):
        # MSSQL opens a savepoint with SAVE TRANSACTION.
        if statement.lstrip().upper().startswith(("SAVEPOINT", "SAVE TRANSACTION")):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestSaveAllIfAbsent:
    def test_writes_every_row_whose_key_is_free(self, test_domain):
        rows = [KeyedRow(key_a="m1", key_b="b"), KeyedRow(key_a="m2", key_b="b")]

        _dao(test_domain)._save_all_if_absent(rows)

        assert _keys(test_domain) == [("m1", "b", None), ("m2", "b", None)]
        assert all(row.state_.is_persisted for row in rows)
        assert [row._version for row in rows] == [0, 0]
        stored = [_dao(test_domain).get(row.id)._version for row in rows]
        assert stored == [0, 0]

    def test_skips_only_the_row_whose_key_is_taken(self, test_domain):
        _dao(test_domain).save(KeyedRow(key_a="m2", key_b="b", note="first"))
        rows = [
            KeyedRow(key_a="m1", key_b="b"),
            KeyedRow(key_a="m2", key_b="b", note="second"),
            KeyedRow(key_a="m3", key_b="b"),
        ]

        _dao(test_domain)._save_all_if_absent(rows)

        assert _keys(test_domain) == [
            ("m1", "b", None),
            ("m2", "b", "first"),
            ("m3", "b", None),
        ]
        assert [row.state_.is_persisted for row in rows] == [True, False, True]
        assert rows[1]._version == -1

    def test_skips_a_single_row_whose_key_is_taken(self, test_domain):
        _dao(test_domain).save(KeyedRow(key_a="m1", key_b="b", note="first"))

        _dao(test_domain)._save_all_if_absent([KeyedRow(key_a="m1", key_b="b")])

        assert _keys(test_domain) == [("m1", "b", "first")]

    def test_a_taken_unique_field_skips_only_its_row(self, test_domain):
        dao = _dao(test_domain, UniqueFieldKeyRow)
        dao.save(UniqueFieldKeyRow(email="taken@example.com"))
        rows = [
            UniqueFieldKeyRow(email="free@example.com"),
            UniqueFieldKeyRow(email="taken@example.com"),
        ]

        dao._save_all_if_absent(rows)

        emails = sorted(row.email for row in dao.query.all().items)
        assert emails == ["free@example.com", "taken@example.com"]
        assert [row.state_.is_persisted for row in rows] == [True, False]

    def test_a_stored_row_beside_new_rows_is_saved_again(self, test_domain):
        stored = KeyedRow(key_a="m1", key_b="b", note="old")
        _dao(test_domain).save(stored)
        stored.note = "new"

        _dao(test_domain)._save_all_if_absent([stored, KeyedRow(key_a="m2", key_b="b")])

        assert _keys(test_domain) == [("m1", "b", "new"), ("m2", "b", None)]

    def test_a_row_inside_an_open_atomic_change_is_rejected(self, test_domain):
        rows = [KeyedRow(key_a="m1", key_b="b"), KeyedRow(key_a="m2", key_b="b")]

        with pytest.raises(IncorrectUsageError), atomic_change(rows[0]):
            _dao(test_domain)._save_all_if_absent(rows)

        assert _keys(test_domain) == []
        assert [row._version for row in rows] == [-1, -1]

    def test_the_port_default_writes_nothing_and_returns_none(self):
        class Adapter(InsertIfAbsentPort):
            def insert_if_absent(self, session, model):
                return True

            def update_if_absent(self, session, model, *, expected_version=None):
                return True

        assert Adapter()._insert_all_in_savepoint(object(), [object()]) is None


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestOneSavepointPerCommit:
    def test_a_commit_saves_its_three_outbox_rows_in_one_savepoint(self, test_domain):
        shipment = Shipment(carrier="DHL")
        shipment.dispatch()

        with _savepoints(test_domain) as savepoints, UnitOfWork():
            test_domain.repository_for(Shipment).add(shipment)

        rows = test_domain._get_outbox_repo("default").find_unprocessed()
        assert sorted(row.target_broker for row in rows) == ["default", "ext1", "ext2"]
        assert len(savepoints) == 1

    def test_a_taken_key_rolls_back_the_batch_and_saves_row_by_row(self, test_domain):
        _dao(test_domain).save(KeyedRow(key_a="m2", key_b="b", note="first"))
        rows = [
            KeyedRow(key_a="m1", key_b="b"),
            KeyedRow(key_a="m2", key_b="b", note="second"),
            KeyedRow(key_a="m3", key_b="b"),
        ]

        with _savepoints(test_domain) as savepoints, UnitOfWork():
            _dao(test_domain)._save_all_if_absent(rows)

        assert _keys(test_domain) == [
            ("m1", "b", None),
            ("m2", "b", "first"),
            ("m3", "b", None),
        ]
        # The rejected batch, then one savepoint per row.
        assert len(savepoints) == 4

    def test_a_single_taken_row_opens_one_savepoint(self, test_domain):
        _dao(test_domain).save(KeyedRow(key_a="m1", key_b="b", note="first"))

        with _savepoints(test_domain) as savepoints, UnitOfWork():
            _dao(test_domain)._save_all_if_absent([KeyedRow(key_a="m1", key_b="b")])

        assert _keys(test_domain) == [("m1", "b", "first")]
        assert len(savepoints) == 1

    def test_a_batch_copies_generated_keys_onto_its_entities(self, test_domain):
        rows = [CountedRow(code="a"), CountedRow(code="b")]

        with _savepoints(test_domain) as savepoints, UnitOfWork():
            _dao(test_domain, CountedRow)._save_all_if_absent(rows)

        assert len(savepoints) == 1
        assert all(row.row_no is not None for row in rows)
        dao = _dao(test_domain, CountedRow)
        assert [dao.get(row.row_no).code for row in rows] == ["a", "b"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestSaveAllIfAbsentAtomicity:
    def test_rollback_undoes_a_batch_written_first_in_the_unit_of_work(
        self, test_domain
    ):
        rows = [KeyedRow(key_a="m1", key_b="b"), KeyedRow(key_a="m2", key_b="b")]

        with pytest.raises(ValueError), UnitOfWork():
            _dao(test_domain)._save_all_if_absent(rows)
            raise ValueError("Forced rollback")

        assert _keys(test_domain) == []

    def test_an_integrity_error_no_unique_key_explains_is_raised(self, test_domain):
        dao = _dao(test_domain, RawKeyedRow)
        dao.save(RawKeyedRow(token="t1"))

        with pytest.raises(IntegrityError), UnitOfWork():
            dao._save_all_if_absent([RawKeyedRow(token="t2"), RawKeyedRow(token="t1")])

        assert sorted(row.token for row in dao.query.all().items) == ["t1"]

    def test_an_earlier_write_error_is_raised_and_the_batch_is_undone(
        self, test_domain
    ):
        raw_dao = _dao(test_domain, RawKeyedRow)
        raw_dao.save(RawKeyedRow(token="t1"))
        rows = [KeyedRow(key_a="m1", key_b="b"), KeyedRow(key_a="m2", key_b="b")]

        with pytest.raises(IntegrityError), UnitOfWork():
            # The duplicate waits in the session until the batch flushes it.
            raw_dao.save(RawKeyedRow(token="t1"))
            _dao(test_domain)._save_all_if_absent(rows)

        assert [(row._version, row.state_.is_persisted) for row in rows] == [
            (-1, False),
            (-1, False),
        ]
        assert _keys(test_domain) == []

    def test_a_pending_write_error_is_raised_before_the_batch_and_logged(
        self, test_domain, caplog
    ):
        raw_dao = _dao(test_domain, RawKeyedRow)
        raw_dao.save(RawKeyedRow(token="t1"))
        # Each key is still unassigned, so the unique-field check sends no
        # query and the batch's own flush is the first to run the duplicate.
        rows = [CountedRow(code="a"), CountedRow(code="b")]

        with (
            caplog.at_level(logging.ERROR, logger="protean.infra.dao"),
            pytest.raises(IntegrityError),
            UnitOfWork(),
        ):
            raw_dao.save(RawKeyedRow(token="t1"))
            _dao(test_domain, CountedRow)._save_all_if_absent(rows)

        assert [(row._version, row.state_.is_persisted) for row in rows] == [
            (-1, False),
            (-1, False),
        ]
        failures = [
            r.message
            for r in caplog.records
            if r.message.startswith("Failed saving entity because")
        ]
        assert len(failures) == 1


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestSaveAllIfAbsentOCCTrace:
    def test_a_rejected_batch_leaves_only_the_written_rows_recorded_as_created(
        self, test_domain
    ):
        _dao(test_domain).save(KeyedRow(key_a="m2", key_b="b"))
        rows = [
            KeyedRow(key_a="m1", key_b="b"),
            KeyedRow(key_a="m2", key_b="b"),
            KeyedRow(key_a="m3", key_b="b"),
        ]

        with occ_trace.capture(), UnitOfWork() as uow:
            _dao(test_domain)._save_all_if_absent(rows)
            created = uow._sessions["default"].info[_OCC_TRACE_CREATED]
            recorded = [model.key_a for _, model in created]

        assert recorded == ["m1", "m3"]
