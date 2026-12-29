"""A ``time`` or ``timedelta`` held in a container or under another name loads back equal on Elasticsearch."""

from datetime import time, timedelta

import pytest

from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import field
from tests.shared import provider_adapter


class Plan(ValueObject):
    lengths: list[timedelta] = field(default_factory=list)


class Schedule(Aggregate):
    gaps: set[timedelta] = field(default_factory=set)
    laps: list[timedelta] = field(default_factory=list)
    splits: list[timedelta | None] = field(default_factory=list)
    opens: list[time] = field(default_factory=list)
    by_day: dict[str, timedelta] = field(default_factory=dict)
    starts: dict[str, time] = field(default_factory=dict)
    rest: timedelta | None = None
    plan: Plan | None = None


class ScheduleModel(DatabaseModel, part_of=Schedule, database_type="elasticsearch"):
    rest = "pause"


@pytest.fixture
def repo(test_domain):
    test_domain.register(Plan)
    test_domain.register(Schedule)
    test_domain.register(ScheduleModel)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        yield test_domain.repository_for(Schedule)
    finally:
        adapter.drop_schema()


@pytest.mark.elasticsearch
class TestContainerItems:
    def test_a_set_of_timedeltas_loads_equal(self, repo):
        schedule = Schedule(gaps={timedelta(hours=1), timedelta(microseconds=-3)})
        repo.add(schedule)

        assert repo.get(schedule.id).gaps == {
            timedelta(hours=1),
            timedelta(microseconds=-3),
        }

    def test_a_list_of_timedeltas_loads_equal(self, repo):
        schedule = Schedule(laps=[timedelta(seconds=90), timedelta(days=2)])
        repo.add(schedule)

        assert repo.get(schedule.id).laps == [timedelta(seconds=90), timedelta(days=2)]

    def test_a_list_of_optional_timedeltas_loads_equal(self, repo):
        schedule = Schedule(splits=[timedelta(seconds=90, microseconds=1), None])
        repo.add(schedule)

        assert repo.get(schedule.id).splits == [
            timedelta(seconds=90, microseconds=1),
            None,
        ]

    def test_a_list_of_times_loads_equal(self, repo):
        schedule = Schedule(opens=[time(9, 0, 0, 5), time(17)])
        repo.add(schedule)

        assert repo.get(schedule.id).opens == [time(9, 0, 0, 5), time(17)]

    def test_a_dict_of_timedeltas_loads_equal(self, repo):
        schedule = Schedule(by_day={"mon": timedelta(hours=8, microseconds=1)})
        repo.add(schedule)

        assert repo.get(schedule.id).by_day == {
            "mon": timedelta(hours=8, microseconds=1)
        }

    def test_a_dict_of_times_loads_equal(self, repo):
        schedule = Schedule(starts={"mon": time(8, 30)})
        repo.add(schedule)

        assert repo.get(schedule.id).starts == {"mon": time(8, 30)}

    def test_a_value_object_list_of_timedeltas_loads_equal(self, repo):
        schedule = Schedule(plan=Plan(lengths=[timedelta(minutes=5)]))
        repo.add(schedule)

        assert repo.get(schedule.id).plan.lengths == [timedelta(minutes=5)]


@pytest.mark.elasticsearch
class TestReferencedAs:
    def test_a_timedelta_under_another_name_loads_equal(self, repo):
        schedule = Schedule(rest=timedelta(minutes=15, microseconds=2))
        repo.add(schedule)

        assert repo.get(schedule.id).rest == timedelta(minutes=15, microseconds=2)

    def test_a_timedelta_under_another_name_filters_by_value(self, repo):
        short = Schedule(rest=timedelta(minutes=5))
        repo.add(short)
        repo.add(Schedule(rest=timedelta(hours=2)))

        items = repo._dao.query.filter(rest__lt=timedelta(hours=1)).all().items

        assert [item.id for item in items] == [short.id]
