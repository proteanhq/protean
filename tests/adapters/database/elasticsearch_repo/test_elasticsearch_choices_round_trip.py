"""A field with ``choices`` saves, loads back equal and filters exactly on Elasticsearch."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from protean import Aggregate
from protean.adapters.database.elasticsearch import _loaded_value
from protean.fields import field
from protean.fields.spec import FieldSpec
from protean.utils.reflection import attributes
from tests.shared import provider_adapter


class Shift(Aggregate):
    day: date | None = field(choices=[date(2026, 1, 1), date(2026, 2, 1)], default=None)
    opens = FieldSpec(time, choices=[time(9), time(17, 30)])
    wait = FieldSpec(timedelta, choices=[timedelta(minutes=5), timedelta(hours=1)])
    since: date | None = None
    rate: float | None = field(choices=[16777216.0, 16777217.0], default=None)
    count: int | None = field(choices=[2, 2147483648], default=None)
    level: float | None = field(choices=[16777217.0, 16777220.0], default=None)
    moment: datetime | None = field(
        choices=[
            datetime(2026, 1, 1, 9, 0, 0, 100, tzinfo=UTC),
            datetime(2026, 1, 1, 9, 0, 0, 200, tzinfo=UTC),
        ],
        default=None,
    )
    span = FieldSpec(
        timedelta, choices=[timedelta(minutes=5), timedelta(days=200_000_000)]
    )


@pytest.fixture
def repo(test_domain):
    test_domain.register(Shift)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        yield test_domain.repository_for(Shift)
    finally:
        adapter.drop_schema()


@pytest.mark.elasticsearch
class TestChoicesRoundTrip:
    def test_date_choices_load_back_as_a_date(self, repo):
        shift = Shift(day=date(2026, 2, 1))
        repo.add(shift)

        loaded = repo.get(shift.id).day

        assert loaded == date(2026, 2, 1)
        assert type(loaded) is date

    def test_time_choices_load_back_equal(self, repo):
        shift = Shift(opens=time(17, 30))
        repo.add(shift)

        assert repo.get(shift.id).opens == time(17, 30)

    def test_timedelta_choices_load_back_equal(self, repo):
        shift = Shift(wait=timedelta(hours=1))
        repo.add(shift)

        assert repo.get(shift.id).wait == timedelta(hours=1)

    def test_a_filter_on_timedelta_choices_matches_the_stored_value(self, repo):
        repo.add(Shift(wait=timedelta(minutes=5)))
        repo.add(Shift(wait=timedelta(hours=1)))

        items = repo.query.filter(wait__gt=timedelta(minutes=30)).all().items

        assert [shift.wait for shift in items] == [timedelta(hours=1)]

    def test_a_filter_on_float_choices_equal_at_32_bits_matches_one(self, repo):
        repo.add(Shift(rate=16777216.0))
        repo.add(Shift(rate=16777217.0))

        items = repo.query.filter(rate=16777217.0).all().items

        assert [shift.rate for shift in items] == [16777217.0]

    def test_a_range_filter_on_float_choices_rounded_at_32_bits(self, repo):
        repo.add(Shift(level=16777217.0))

        items = repo.query.filter(level__gt=16777216.0).all().items

        assert [shift.level for shift in items] == [16777217.0]

    def test_a_filter_on_datetime_choices_finer_than_a_millisecond(self, repo):
        first = datetime(2026, 1, 1, 9, 0, 0, 100, tzinfo=UTC)
        repo.add(Shift(moment=first))
        repo.add(Shift(moment=datetime(2026, 1, 1, 9, 0, 0, 200, tzinfo=UTC)))

        items = repo.query.filter(moment=first).all().items

        assert [shift.moment for shift in items] == [first]

    def test_timedelta_choices_beyond_64_bits_load_back_equal(self, repo):
        shift = Shift(span=timedelta(days=200_000_000))
        repo.add(shift)

        assert repo.get(shift.id).span == timedelta(days=200_000_000)

    def test_int_choices_beyond_32_bits_load_back_equal(self, repo):
        shift = Shift(count=2147483648)
        repo.add(shift)

        assert repo.get(shift.id).count == 2147483648

    def test_only_returns_a_plain_date_as_stored(self, repo):
        repo.add(Shift(since=date(2026, 1, 1)))

        records = repo.query.only("since").all().items

        assert [record.since for record in records] == ["2026-01-01"]


@pytest.mark.elasticsearch
class TestLoadedDate:
    def test_iso_text_loads_as_a_date(self):
        loaded = _loaded_value(attributes(Shift)["day"], "2026-01-01")
        assert loaded == date(2026, 1, 1)
        assert type(loaded) is date

    def test_text_that_holds_no_date_comes_back_unchanged(self):
        assert _loaded_value(attributes(Shift)["day"], "Monday") == "Monday"

    def test_a_missing_value_comes_back_as_none(self):
        assert _loaded_value(attributes(Shift)["day"], None) is None
