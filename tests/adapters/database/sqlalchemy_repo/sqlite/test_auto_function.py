import pytest
from sqlalchemy import inspect

from protean import Aggregate, Domain
from protean.fields import auto
from tests.shared import provider_adapter

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]


def test_auto_identifier_column_follows_its_annotation_on_a_uuid_domain():
    class Customer(Aggregate):
        key: str = auto(identifier=True)

    domain = Domain(
        name="AutoColumns",
        config={
            "databases": {
                "default": {
                    "provider": "sqlite",
                    "database_uri": "sqlite:///:memory:",
                }
            },
            "identity_type": "uuid",
        },
    )
    try:
        domain.register(Customer)
        domain.init(traverse=False)
        with domain.domain_context():
            provider = provider_adapter(domain, "default")
            provider.create_schema()
            columns = inspect(provider._engine).get_columns("customer")
            key_column = next(column for column in columns if column["name"] == "key")

            assert (
                key_column["type"].compile(provider._engine.dialect) == "VARCHAR(255)"
            )
    finally:
        domain.close()
