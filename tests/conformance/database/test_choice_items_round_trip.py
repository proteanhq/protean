"""Items with ``choices`` in a list or a set round-trip on every database adapter."""

from datetime import date, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal

import pytest

from protean import Aggregate
from protean.fields import FieldSpec, field
from protean.port.database import DatabaseCapabilities

type OpeningTime = Annotated[time, field(choices=[time(9), time(11)])]
type Holiday = Annotated[date, field(choices=[date(2024, 12, 25), date(2025, 1, 1)])]
type Shift = Annotated[
    timedelta, field(choices=[timedelta(hours=-1), timedelta(hours=2)])
]
type Fare = Annotated[Decimal, field(choices=[Decimal("1.50"), Decimal("2.00")])]


HolidayValue = Literal[date(2024, 12, 25), date(2025, 1, 1)]


def holiday_list() -> FieldSpec:
    """Return a list field whose item spec, and not its annotation, holds the choices."""
    return FieldSpec(
        list[HolidayValue],
        content_type=FieldSpec(date, choices=[date(2024, 12, 25), date(2025, 1, 1)]),
        default=list,
    )


class Branch(Aggregate):
    opens: list[OpeningTime] = field(default_factory=list)
    closed_on: list[Holiday] = field(default_factory=list)
    shifts: list[Shift] = field(default_factory=list)
    fares: list[Fare] = field(default_factory=list)
    opens_set: set[OpeningTime] = field(default_factory=set)
    closed_on_set: set[Holiday] = field(default_factory=set)
    shifts_set: set[Shift] = field(default_factory=set)
    fares_set: set[Fare] = field(default_factory=set)
    holidays = holiday_list()
    prices = FieldSpec(
        list[Literal[Decimal("2.00")]],
        content_type=FieldSpec(Decimal, choices=[Decimal("2.00")]),
        default=list,
    )
    holiday_weeks = FieldSpec(
        list[list[HolidayValue]], content_type=holiday_list(), default=list
    )


VALUES = {
    "opens": [time(11), time(9)],
    "closed_on": [date(2025, 1, 1)],
    "shifts": [timedelta(hours=2), timedelta(hours=-1)],
    "fares": [Decimal("2.00")],
    "holidays": [date(2025, 1, 1)],
    "prices": [Decimal("2.00")],
    "opens_set": {time(11), time(9)},
    "closed_on_set": {date(2025, 1, 1), date(2024, 12, 25)},
    "shifts_set": {timedelta(hours=2), timedelta(hours=-1)},
    "fares_set": {Decimal("2.00"), Decimal("1.50")},
}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Branch)
    test_domain.init(traverse=False)


# Each field is saved alone, so a type that fails to load fails only its own case.
@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize("name", VALUES)
def test_choice_items_load_equal(test_domain, db, name):
    repo = test_domain.repository_for(Branch)
    branch = Branch(**{name: VALUES[name]})
    repo.add(branch)

    loaded = getattr(repo.get(branch.id), name)

    assert loaded == VALUES[name]
    assert type(loaded) is type(getattr(branch, name))
    assert {type(item) for item in loaded} == {type(item) for item in VALUES[name]}
    assert sorted(map(str, loaded)) == sorted(map(str, VALUES[name]))


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_choice_items_of_a_nested_list_load_equal(test_domain, db):
    # PostgreSQL stores a nested list only when its inner lists have one length.
    weeks = [[date(2024, 12, 25)], [date(2025, 1, 1)]]
    repo = test_domain.repository_for(Branch)
    branch = Branch(holiday_weeks=weeks)
    repo.add(branch)

    assert repo.get(branch.id).holiday_weeks == weeks
