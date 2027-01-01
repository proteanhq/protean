"""A ``datetime`` value saves and loads as the same UTC instant when the PostgreSQL session runs in another time zone."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field
from tests.shared import POSTGRES_URI, provider_adapter

# psycopg passes ``options`` to the server, which sets the session time zone.
KOLKATA_SESSION_URI = f"{POSTGRES_URI}?options=-c%20TimeZone%3DAsia%2FKolkata"


class Booking(Aggregate):
    at: datetime | None = None
    moment: datetime | None = field(
        choices=[datetime(2026, 1, 1, 9), datetime(2026, 1, 1, 17)], default=None
    )
    times: list[datetime] = field(default_factory=list)


@pytest.mark.postgresql
@pytest.mark.no_test_domain
def test_values_round_trip_in_a_non_utc_session():
    domain = Domain(
        name="PostgresDateTimeUTC",
        config={
            "databases": {
                "default": {
                    "provider": "postgresql",
                    "database_uri": KOLKATA_SESSION_URI,
                }
            }
        },
    )
    try:
        domain.register(Booking)
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain.repository_for(Booking)
            # Reading the DAO registers the table in the provider's metadata.
            repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)
            try:
                booking = Booking(
                    at=datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2))),
                    moment=datetime(2026, 1, 1, 9),
                    times=[
                        datetime(2026, 1, 1, 9),
                        datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2))),
                    ],
                )
                repo.add(booking)
                loaded = repo.get(booking.id)
                found = repo.query.filter(
                    times__any=datetime(2026, 1, 1, 9, tzinfo=UTC)
                ).all()
                with provider._engine.connect() as conn:
                    session_zone = conn.exec_driver_sql("SHOW TimeZone").scalar()
            finally:
                provider._metadata.drop_all(provider._engine)

        assert session_zone == "Asia/Kolkata"
        assert loaded.at == datetime(2026, 1, 1, 9, tzinfo=UTC)
        assert loaded.at.tzinfo is UTC
        assert loaded.moment == datetime(2026, 1, 1, 9, tzinfo=UTC)
        assert loaded.times == [
            datetime(2026, 1, 1, 9, tzinfo=UTC),
            datetime(2026, 1, 1, 9, tzinfo=UTC),
        ]
        assert [item.id for item in found.items] == [booking.id]
    finally:
        domain.close()
