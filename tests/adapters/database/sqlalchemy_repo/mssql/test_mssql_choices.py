"""A ``String`` with ``choices`` keeps its ``max_length`` on a SQL Server key column.

SQL Server needs a length on a key column. The provider is built without a
connection, so these tests compile the table and stop there. They need
``pyodbc``, so they belong in the ``mssql`` directory.
"""

import pytest

from protean import Aggregate, Domain
from protean.adapters.database.sqlalchemy import MssqlDatabase
from protean.exceptions import IncorrectUsageError
from protean.fields import String, field
from tests.shared import MSSQL_URI

pytestmark = [pytest.mark.mssql, pytest.mark.no_test_domain]


class UniqueStatus(Aggregate):
    status: str | None = field(
        max_length=20, choices=["draft", "published"], unique=True, default=None
    )


class UnboundedStatus(Aggregate):
    status: String(max_length=None, choices=["draft", "published"], unique=True)


def build_table(aggregate_cls):
    domain = Domain(
        name="MSSQL choices",
        config={"databases": {"default": {"provider": "memory"}}},
    )
    try:
        domain.register(aggregate_cls)
        domain.init(traverse=False)
        provider = MssqlDatabase(
            name="mssql",
            domain=domain,
            config={"provider": "mssql", "database_uri": MSSQL_URI},
        )
        with domain.domain_context():
            return provider.model_for(aggregate_cls).__table__
    finally:
        domain.close()


def test_a_unique_string_with_choices_keeps_its_length():
    column = build_table(UniqueStatus).c["status"]

    assert column.type.length == 20
    assert column.unique is True


def test_a_unique_string_with_choices_and_no_max_length_is_rejected():
    with pytest.raises(IncorrectUsageError) as exc:
        build_table(UnboundedStatus)

    assert "status" in str(exc.value)
