"""PostgreSQL stores every digit of a ``Decimal`` with no ``precision`` and ``scale``."""

import decimal

import pytest

from protean import Aggregate, Domain
from tests.shared import POSTGRES_URI, provider_adapter


class Measurement(Aggregate):
    reading: decimal.Decimal


@pytest.mark.postgresql
@pytest.mark.no_test_domain
def test_a_decimal_with_neither_argument_loads_back_equal():
    value = decimal.Decimal("0.12345678901234567890123")
    domain = Domain(
        name="PostgresDecimal",
        config={
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            }
        },
    )
    try:
        domain.register(Measurement)
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain.repository_for(Measurement)
            # Reading the DAO registers the table in the provider's metadata.
            repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)
            try:
                measurement = Measurement(reading=value)
                repo.add(measurement)
                loaded = repo.get(measurement.id)
            finally:
                provider._metadata.drop_all(provider._engine)

        assert loaded.reading == value
    finally:
        domain.close()
