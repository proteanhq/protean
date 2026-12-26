from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Annotated
from uuid import UUID

import pytest

from protean import Aggregate, Entity, Event
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ValidationError
from protean.fields import (
    Date,
    DateTime,
    HasMany,
    Identifier,
    List,
    Status,
    String,
    field,
)
from protean.fields import Decimal as DecimalField


class User(Aggregate, fact_events=True):
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=["ACTIVE", "ARCHIVED"])


class Member(Aggregate, fact_events=True):
    name: String(max_length=50, required=True)


class MemberJoined(Event, part_of=Member):
    member_id: Identifier(required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Member)
    test_domain.register(MemberJoined)
    test_domain.init(traverse=False)


@pytest.fixture
def event(test_domain):
    user = User(name="John Doe", email="john.doe@example.com")
    test_domain.repository_for(User).add(user)

    event_messages = test_domain.event_store.read(f"test::user-fact-{user.id}")
    assert len(event_messages) == 1

    event = event_messages[0].to_domain_object()

    return event


def test_generation_of_first_fact_event_on_persistence(event):
    assert event is not None
    assert event.__class__.__name__ == "UserFactEvent"
    assert event.name == "John Doe"
    assert event.email == "john.doe@example.com"


def test_fact_event_version_metadata(event):
    assert event._metadata.headers.id.endswith("-0.1")
    assert event._metadata.domain.sequence_id == "0.1"


def test_fact_event_version_metadata_after_second_edit(test_domain):
    user = User(name="John Doe", email="john.doe@example.com")
    test_domain.repository_for(User).add(user)

    refreshed_user = test_domain.repository_for(User).get(user.id)
    refreshed_user.name = "Jane Doe"
    test_domain.repository_for(User).add(refreshed_user)

    event_messages = test_domain.event_store.read(f"test::user-fact-{user.id}")
    assert len(event_messages) == 2

    event = event_messages[1].to_domain_object()

    assert event._metadata.headers.id.endswith("-1.1")
    assert event._metadata.domain.sequence_id == "1.1"


def test_fact_events_on_same_instance_carry_the_saved_version(test_domain):
    repo = test_domain.repository_for(User)
    user = User(name="John Doe", email="john.doe@example.com")
    repo.add(user)

    user.name = "Jane Doe"
    repo.add(user)

    event_messages = test_domain.event_store.read(f"test::user-fact-{user.id}")
    assert len(event_messages) == 2

    events = [message.to_domain_object() for message in event_messages]
    assert [event._metadata.domain.sequence_id for event in events] == ["0.1", "1.1"]
    assert events[0]._metadata.headers.id.endswith("-0.1")
    assert events[1]._metadata.headers.id.endswith("-1.1")
    assert events[1].name == "Jane Doe"


def test_fact_event_follows_a_regular_event_raised_in_the_same_save(test_domain):
    member = Member(name="John Doe")
    member.raise_(MemberJoined(member_id=member.id))
    test_domain.repository_for(Member).add(member)

    own = test_domain.event_store.read(f"test::member-{member.id}")
    fact = test_domain.event_store.read(f"test::member-fact-{member.id}")
    assert len(own) == 1
    assert len(fact) == 1

    assert own[0].to_domain_object()._metadata.headers.id == (
        f"test::member-{member.id}-0.1"
    )
    assert fact[0].to_domain_object()._metadata.headers.id == (
        f"test::member-fact-{member.id}-0.2"
    )


def _joined_positions(test_domain, member):
    messages = test_domain.event_store.read(f"test::member-{member.id}")
    return [message.metadata.event_store.position for message in messages]


def test_a_fact_event_does_not_move_the_aggregate_stream_position(test_domain):
    member = Member(name="John Doe")
    member.raise_(MemberJoined(member_id=member.id))
    test_domain.repository_for(Member).add(member)

    assert member._event_position == 0


def test_an_instance_with_fact_events_raises_again_after_a_save(test_domain):
    repo = test_domain.repository_for(Member)
    member = Member(name="John Doe")
    member.raise_(MemberJoined(member_id=member.id))
    repo.add(member)

    member.name = "Jane Doe"
    member.raise_(MemberJoined(member_id=member.id))
    repo.add(member)

    assert _joined_positions(test_domain, member) == [0, 1]


def test_an_instance_with_fact_events_saves_twice_in_one_unit_of_work(test_domain):
    repo = test_domain.repository_for(Member)
    member = Member(name="John Doe")
    repo.add(member)

    with UnitOfWork():
        loaded = repo.get(member.id)
        loaded.raise_(MemberJoined(member_id=member.id))
        repo.add(loaded)

        loaded.name = "Jane Doe"
        loaded.raise_(MemberJoined(member_id=member.id))
        repo.add(loaded)

    assert _joined_positions(test_domain, member) == [0, 1]


class Color(Enum):
    RED = "red"
    GREEN = "green"
    BLUE = "blue"


class Closure(Entity):
    day: date = field(choices=[date(2024, 5, 1), date(2024, 6, 1)])


class Venue(Aggregate, fact_events=True):
    opens: time = field(choices=[time(9), time(11)])
    day: date = field(choices=[date(2024, 5, 1), date(2024, 6, 1)])
    length: timedelta = field(choices=[timedelta(hours=1), timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])
    starts_at: datetime = field(
        choices=[datetime(2024, 6, 1, 9, tzinfo=UTC), datetime(2024, 6, 1, tzinfo=UTC)]
    )
    code: UUID = field(choices=[UUID(int=1), UUID(int=2)])
    seal: bytes = field(choices=[b"\x00\xff", b"wax"])
    color: Color = field(choices=[Color.RED, Color.BLUE])
    closures = HasMany(Closure)


VENUE = {
    "opens": time(11),
    "day": date(2024, 6, 1),
    "length": timedelta(hours=2),
    "price": Decimal("2.00"),
    "starts_at": datetime(2024, 6, 1, 9, tzinfo=UTC),
    "code": UUID(int=2),
    "seal": b"\x00\xff",
    "color": Color.BLUE,
}


@pytest.fixture
def venue_fact(test_domain):
    test_domain.register(Venue)
    test_domain.register(Closure, part_of=Venue)
    test_domain.init(traverse=False)

    venue = Venue(**VENUE)
    venue.add_closures(Closure(day=date(2024, 6, 1)))
    test_domain.repository_for(Venue).add(venue)

    [message] = test_domain.event_store.read(f"test::venue-fact-{venue.id}")
    return message.to_domain_object()


def test_a_fact_event_holds_the_choices_of_the_saved_aggregate(venue_fact):
    held = {name: getattr(venue_fact, name) for name in VENUE}

    assert held == VENUE
    assert str(held["price"]) == "2.00"


def test_a_fact_event_holds_the_choices_of_a_child_entity(venue_fact):
    [closure] = venue_fact.closures

    assert closure.day == date(2024, 6, 1)


type OpeningTime = Annotated[time, field(choices=[time(9), time(11)])]
type Holiday = Annotated[date, field(choices=[date(2024, 12, 25), date(2025, 1, 1)])]
type Shift = Annotated[
    timedelta, field(choices=[timedelta(hours=-1), timedelta(hours=2)])
]
type Fare = Annotated[Decimal, field(choices=[Decimal("1.50"), Decimal("2.00")])]


class Lamp(Enum):
    OFF = 0
    ON = 1


class Term(Enum):
    SPRING = datetime(2025, 3, 1, tzinfo=UTC)
    AUTUMN = datetime(2025, 9, 1, tzinfo=UTC)


class Branch(Aggregate, fact_events=True):
    opens: list[OpeningTime] = field(default_factory=list)
    closed_on: list[Holiday] = field(default_factory=list)
    shifts: list[Shift] = field(default_factory=list)
    fares: list[Fare] = field(default_factory=list)
    holidays = List(content_type=Date(choices=[date(2024, 12, 25), date(2025, 1, 1)]))
    prices = List(content_type=DecimalField(choices=[Decimal("2.00")]))
    starts = List(content_type=DateTime(choices=[datetime(2025, 1, 1, 9)]))
    lamps = List(content_type=Status(Lamp))
    terms = List(content_type=Status(Term))


BRANCH = {
    "opens": [time(11), time(9)],
    "closed_on": [date(2025, 1, 1)],
    "shifts": [timedelta(hours=2), timedelta(hours=-1)],
    "fares": [Decimal("2.00")],
    "holidays": [date(2025, 1, 1)],
    "prices": [Decimal("2.00")],
    "starts": [datetime(2025, 1, 1, 9, tzinfo=UTC)],
    "lamps": [1, 0],
    "terms": [Term.AUTUMN.value],
}


def _branch_fact(test_domain, **values):
    test_domain.register(Branch)
    test_domain.init(traverse=False)

    branch = Branch(**values)
    test_domain.repository_for(Branch).add(branch)

    [message] = test_domain.event_store.read(f"test::branch-fact-{branch.id}")
    return message.to_domain_object()


# Each field is saved alone, so a type that fails to save fails only its own case.
@pytest.mark.parametrize("name", BRANCH)
def test_a_fact_event_holds_the_choice_items_of_the_saved_aggregate(test_domain, name):
    held = getattr(_branch_fact(test_domain, **{name: BRANCH[name]}), name)

    assert held == BRANCH[name]
    assert [str(item) for item in held] == [str(item) for item in BRANCH[name]]


def test_a_fact_event_refuses_the_text_of_a_status_item(test_domain):
    fact = _branch_fact(test_domain, lamps=[1])

    for element_cls, values in ((Branch, {}), (type(fact), {"id": fact.id})):
        assert element_cls(**values, lamps=[1]).lamps == [1]
        with pytest.raises(ValidationError) as exc:
            element_cls(**values, lamps=["1"])
        assert list(exc.value.messages) == ["lamps"]
