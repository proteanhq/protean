"""A ``DateTime`` value loaded through the repository equals the value held before the save, on every provider."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import DateTime
from protean.port.database import DatabaseCapabilities


class Appointment(BaseAggregate):
    at = DateTime()
    moment = DateTime(choices=[datetime(2026, 1, 1, 9), datetime(2026, 1, 1, 17)])


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Appointment)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_loaded_values_equal_the_held_values_and_are_utc_aware(test_domain, db):
    # Requests ``db`` so the table exists before the row is added.
    repo = test_domain.repository_for(Appointment)
    appointment = Appointment(
        at=datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2))),
        moment=datetime(2026, 1, 1, 9),
    )
    held_at, held_moment = appointment.at, appointment.moment
    repo.add(appointment)

    loaded = repo.get(appointment.id)

    assert held_at == held_moment == datetime(2026, 1, 1, 9, tzinfo=UTC)
    assert loaded.at == held_at
    assert loaded.moment == held_moment
    assert loaded.at.utcoffset() == timedelta(0)
    assert loaded.moment.utcoffset() == timedelta(0)
