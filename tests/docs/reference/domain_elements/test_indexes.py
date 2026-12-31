import pytest

from protean import Aggregate, DatabaseModel, Index
from protean.core.index import RawIndex
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


def test_declared_indexes_appear_in_meta_in_order():
    example = load_example("reference/domain-elements/indexes/001/domain.py")

    indexes = example.Order.meta_.indexes
    assert len(indexes) == 3
    composite, unique_email, partial = indexes

    assert composite.fields == ("status", "priority")
    assert composite.desc == ("priority",)
    assert composite.unique is False

    assert unique_email.fields == ("email",)
    assert unique_email.unique is True

    assert partial.fields == ("status",)
    assert partial.name == "ix_active"
    assert partial.where.children == [("status__in", ["pending", "failed"])]


def test_names_are_derived_as_the_naming_table_shows():
    example = load_example("reference/domain-elements/indexes/001/domain.py")

    composite, unique_email, partial = example.Order.meta_.indexes
    table = example.Order.meta_.schema_name

    assert table == "order"
    assert composite.resolved_name(table) == "ix_order_status_priority"
    assert unique_email.resolved_name(table) == "uq_order_email"
    assert partial.resolved_name(table) == "ix_active"


def test_memory_provider_enforces_the_unique_index():
    example = load_example("reference/domain-elements/indexes/001/domain.py")

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Order)
        repo.add(example.Order(email="jane@example.com", status="pending", priority=1))
        # A different email is accepted.
        repo.add(example.Order(email="john@example.com", status="pending", priority=1))

        with pytest.raises(ValidationError):
            repo.add(
                example.Order(email="jane@example.com", status="failed", priority=2)
            )


def test_an_index_on_an_undeclared_field_fails_init():
    example = load_example("reference/domain-elements/indexes/001/domain.py")

    class Shipment(Aggregate, indexes=[Index("region")]):
        status: str | None = field(max_length=20, default=None)

    example.domain.register(Shipment)

    with pytest.raises(IncorrectUsageError) as exc:
        example.domain.init()

    assert "region" in str(exc.value)


def test_from_sql_declares_a_raw_index_for_postgresql():
    example = load_example("reference/domain-elements/indexes/002/domain.py")

    assert not example.Order.meta_.indexes
    indexes = example.OrderModel.meta_.indexes
    assert len(indexes) == 1
    raw = indexes[0]

    assert isinstance(raw, RawIndex)
    assert raw.dialect == "postgresql"
    assert raw.ddl == (
        'CREATE INDEX ix_order_data_gin ON "order" USING gin (data jsonb_path_ops)'
    )


def test_from_sql_rejects_a_misspelled_dialect():
    example = load_example("reference/domain-elements/indexes/002/domain.py")

    class Audit(Aggregate):
        data: str | None = None

    example.domain.register(Audit)

    with pytest.raises(IncorrectUsageError) as exc:

        class AuditModel(
            DatabaseModel,
            part_of=Audit,
            indexes=[Index.from_sql("postgres", "CREATE INDEX ix_a ON audit (data)")],
        ):
            pass

        example.domain.register(AuditModel)
        example.domain.init()

    assert "postgres" in str(exc.value)


def test_from_sql_on_the_aggregate_is_rejected():
    example = load_example("reference/domain-elements/indexes/002/domain.py")

    with pytest.raises(IncorrectUsageError) as exc:

        class Audit(
            Aggregate,
            indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_a ON audit (data)")],
        ):
            data: str | None = None

        example.domain.register(Audit)
        example.domain.init()

    assert "class <Model>(DatabaseModel, part_of=Audit)" in str(exc.value)
