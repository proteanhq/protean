"""An ``Integer`` field with ``choices`` gets an ``INTEGER`` column on PostgreSQL.

A ``VARCHAR`` column loads the value back as a string, which fails the field's
``Literal[1, 2, 3]`` check.
"""

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.fields import Integer, String
from tests.shared import POSTGRES_URI, provider_adapter


class Grade(Aggregate):
    status: String(max_length=20, choices=["open", "closed"], required=True)
    level: Integer(choices=[1, 2, 3], required=True)


@pytest.mark.postgresql
@pytest.mark.no_test_domain
def test_choices_columns_save_and_load_back():
    domain = Domain(
        name="PostgresChoices",
        config={
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            }
        },
    )
    try:
        domain.register(Grade)
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain.repository_for(Grade)
            provider = provider_adapter(domain, "default")
            columns = repo._dao.database_model_cls.__table__.columns
            dialect = provider._engine.dialect
            assert columns["status"].type.compile(dialect=dialect) == "VARCHAR(20)"
            assert columns["level"].type.compile(dialect=dialect) == "INTEGER"

            provider._metadata.create_all(provider._engine)
            try:
                saved = Grade(status="open", level=2)
                repo.add(saved)
                loaded = repo.get(saved.id)
            finally:
                provider._metadata.drop_all(provider._engine)

        assert loaded.level == 2
        assert type(loaded.level) is int
        assert loaded.status == "open"
    finally:
        domain.close()
