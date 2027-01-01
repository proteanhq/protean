from contextlib import contextmanager
from datetime import datetime
from enum import Enum, IntEnum
from pathlib import Path

import pytest

from protean import Aggregate, Domain, Entity, ValueObject
from protean._deprecation import (
    RemovedInProtean020Warning,
    RemovedInProtean021Warning,
)
from protean.exceptions import ValidationError
from protean.fields import Reference, field
from protean.utils.eventing import Message
from protean.utils.reflection import attributes, declared_fields
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

# The page wraps its prose, so tests compare text with whitespace collapsed.
FLAT_PAGE = " ".join(
    (Path(__file__).parents[4] / "docs/reference/fields/arguments.md")
    .read_text(encoding="utf-8")
    .split()
)


@contextmanager
def _domain_of(*elements):
    domain = Domain(name="Library")
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def test_required_name_rejects_a_missing_value():
    example = load_example("guides/domain-definition/fields/options/001/domain.py")

    with example.domain.domain_context():
        person = example.Person(name="John Doe")
        with pytest.raises(ValidationError) as exc:
            example.Person()

    assert person.name == "John Doe"
    assert exc.value.messages == {"name": ["is required"]}


def test_identifier_email_is_the_identity_and_is_required():
    example = load_example("guides/domain-definition/fields/options/002/domain.py")

    with example.domain.domain_context():
        person = example.Person(email="john.doe@example.com", name="John Doe")
        with pytest.raises(ValidationError) as exc:
            example.Person(name="John Doe")

    assert declared_fields(person)["email"].identifier is True
    assert "id" not in declared_fields(person)
    assert exc.value.messages == {"email": ["is required"]}


def test_callable_default_fills_in_created_at():
    example = load_example("guides/domain-definition/fields/options/003/domain.py")

    with example.publishing.domain_context():
        post = example.Post(title="Foo")

    assert isinstance(post.created_at, datetime)
    assert post.created_at.tzinfo is not None
    assert post.to_dict()["title"] == "Foo"


def test_list_default_gives_each_adult_its_own_list():
    example = load_example("guides/domain-definition/fields/options/004/domain.py")

    with example.domain.domain_context():
        first = example.Adult(name="John Doe")
        second = example.Adult(name="Jane Doe")

    assert first.topics == ["Music", "Cinema", "Politics"]
    first.topics.append("Sports")
    assert second.topics == ["Music", "Cinema", "Politics"]


def test_lambda_default_picks_one_of_the_dice_sides():
    example = load_example("guides/domain-definition/fields/options/005/domain.py")

    with example.domain.domain_context():
        dice = example.Dice()

    assert dice.sides in [4, 6, 8, 10, 12, 20]
    assert 1 <= dice.throw() <= dice.sides


def test_unique_email_rejects_a_second_person_with_the_same_email():
    example = load_example("guides/domain-definition/fields/options/006/domain.py")

    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Person)
        repo.add(example.Person(name="John Doe", email="john.doe@example.com"))
        with pytest.raises(ValidationError) as exc:
            repo.add(example.Person(name="Jane Doe", email="john.doe@example.com"))

    assert declared_fields(example.Person)["email"].unique is True
    assert exc.value.messages == {
        "email": ["Person with email 'john.doe@example.com' is already present."]
    }


def test_unique_seat_rejects_a_second_ticket_for_the_same_row_and_number():
    example = load_example("guides/domain-definition/fields/options/015/domain.py")
    Seat, Ticket = example.Seat, example.Ticket

    with example.domain.domain_context():
        repo = example.domain.repository_for(Ticket)
        repo.add(Ticket(holder="John Doe", seat=Seat(row="A", number=7)))
        repo.add(Ticket(holder="Jane Doe", seat=Seat(row="A", number=8)))
        with pytest.raises(ValidationError) as exc:
            repo.add(Ticket(holder="Jim Doe", seat=Seat(row="A", number=7)))

        assert repo.query.all().total == 2
    assert list(exc.value.messages) == ["seat"]


def test_a_membership_rejects_a_second_record_for_the_same_team_and_user():
    example = load_example("guides/domain-definition/fields/options/016/domain.py")
    Membership = example.Membership

    with example.domain.domain_context():
        repo = example.domain.repository_for(Membership)
        repo.add(Membership(team_id="red", user_id="ana"))
        repo.add(Membership(team_id="red", user_id="ben"))
        repo.add(Membership(team_id="blue", user_id="ana"))
        with pytest.raises(ValidationError):
            repo.add(Membership(team_id="red", user_id="ana"))

        assert repo.query.all().total == 3


def test_choices_accept_a_listed_status_and_reject_another():
    example = load_example("guides/domain-definition/fields/options/007/domain.py")

    with example.domain.domain_context():
        building = example.Building(name="Atlantis", floors=3, status="WIP")
        with pytest.raises(ValidationError) as exc:
            building.status = "COMPLETED"

    assert building.status is example.BuildingStatus.WIP
    assert exc.value.messages == {"status": ["Input should be 'WIP' or 'DONE'"]}


def test_the_database_model_stores_name_under_fullname():
    example = load_example("guides/domain-definition/fields/options/008/domain.py")

    assert list(declared_fields(example.Person)) == ["email", "name", "id"]
    assert list(attributes(example.Person)) == ["email", "name", "id", "_version"]
    assert example.PersonMemoryModel.stored_names()["name"] == "fullname"


def test_description_is_kept_on_the_permit_field():
    example = load_example("guides/domain-definition/fields/options/009/domain.py")

    with example.domain.domain_context():
        building = example.Building(permit=["Fire safety"])
        with pytest.raises(ValidationError) as exc:
            example.Building()

    assert declared_fields(example.Building)["permit"].description == (
        "Licences and Approvals"
    )
    assert building.permit == ["Fire safety"]
    assert "permit" in exc.value.messages


def test_custom_validator_accepts_mydomain_and_rejects_other_domains():
    example = load_example("guides/domain-definition/fields/options/010/domain.py")

    with example.domain.domain_context():
        employee = example.Employee(email="john@mydomain.com")
        with pytest.raises(ValidationError) as exc:
            example.Employee(email="john@otherdomain.com")

    assert employee.to_dict() == {"email": "john@mydomain.com", "_version": -1}
    assert exc.value.messages == {"email": ["Email does not belong to mydomain.com"]}


def test_error_messages_replace_the_default_texts():
    example = load_example("guides/domain-definition/fields/options/011/domain.py")

    with example.domain.domain_context():
        with pytest.raises(ValidationError) as missing:
            example.Building(floors=2)
        with pytest.raises(ValidationError) as too_low:
            example.Building(name="Atlantis", floors=0)

    assert missing.value.messages == {"name": ["Name the building"]}
    assert too_low.value.messages == {"floors": ["A building has at least 1 floor"]}


def _stored_order_placed(event_type: str, data: dict) -> dict:
    return {
        "data": data,
        "metadata": {
            "headers": {
                "id": "m1",
                "type": event_type,
                "time": "2025-01-01T00:00:00+00:00",
                "stream": "ordering::order-o1",
            },
            "envelope": {"specversion": "1.0"},
            "domain": {
                "fqn": "OrderPlaced",
                "kind": "EVENT",
                "origin_stream": None,
                "stream_category": "ordering::order",
                "version": 1,
                "sequence_id": "0",
                "asynchronous": True,
            },
        },
    }


def test_renamed_from_loads_old_keys_into_the_renamed_fields():
    example = load_example("guides/domain-definition/fields/options/012/domain.py")
    stored = _stored_order_placed(
        example.OrderPlaced.__type__, {"order_id": "o1", "name": "Alice", "sum": 3.0}
    )

    with example.domain.domain_context():
        event = Message.deserialize(stored, validate=False).to_domain_object()

    assert isinstance(event, example.OrderPlaced)
    assert event.customer_name == "Alice"
    assert event.total == 3.0


def test_renamed_from_prefers_the_current_name_when_both_are_present():
    example = load_example("guides/domain-definition/fields/options/012/domain.py")
    stored = _stored_order_placed(
        example.OrderPlaced.__type__,
        {"order_id": "o1", "name": "Alice", "customer_name": "Bob", "amount": 2.0},
    )

    with example.domain.domain_context():
        event = Message.deserialize(stored, validate=False).to_domain_object()

    assert event.customer_name == "Bob"
    assert event.total == 2.0
    assert "name" not in event.to_dict()


def test_renamed_from_is_emitted_into_the_ir():
    example = load_example("guides/domain-definition/fields/options/012/domain.py")

    ir = example.domain.to_ir()
    clusters = list(ir["clusters"].values())
    assert len(clusters) == 1
    events = list(clusters[0]["events"].values())
    assert len(events) == 1

    assert events[0]["fields"]["customer_name"]["renamed_from"] == ["name"]
    assert events[0]["fields"]["total"]["renamed_from"] == ["amount", "sum"]


def test_init_false_fields_start_with_their_default_and_none():
    example = load_example("guides/domain-definition/fields/options/013/domain.py")

    with example.domain.domain_context():
        order = example.Order(customer="Alice")
        assert order.status == example.OrderStatus.DRAFT
        assert order.placed_at is None

        order.place()

    assert order.status == example.OrderStatus.PLACED
    assert order.placed_at is not None
    fields = example.Order.__protean_field_meta__
    assert fields["status"].init is False
    assert fields["placed_at"].init is False
    assert fields["customer"].init is True


def test_frozen_field_refuses_assignment_after_construction():
    example = load_example("guides/domain-definition/fields/options/014/domain.py")

    with example.domain.domain_context():
        account = example.Account(email="al@example.com", signup_channel="web")
        assert account.signup_channel == "web"

        with pytest.raises(ValidationError) as exc:
            account.signup_channel = "store"

        assert exc.value.messages == {
            "signup_channel": ["is frozen and cannot be changed"]
        }
        assert account.signup_channel == "web"
        assert example.Account.__protean_field_meta__["signup_channel"].frozen


def test_init_false_field_is_refused_by_the_constructor():
    example = load_example("guides/domain-definition/fields/options/013/domain.py")

    with example.domain.domain_context():
        with pytest.raises(TypeError) as exc:
            example.Order(customer="Alice", status=example.OrderStatus.PLACED)

    message = str(exc.value)
    assert "Order" in message
    assert "`status`" in message
    assert "init=False" in message


class _StrSize(Enum):
    SMALL = "S"


class _IntSize(IntEnum):
    SMALL = 1


def test_a_strict_model_refuses_text_for_int_enum_choices_only():
    assert (
        "field over an Enum of `int` values. A `time` field, a `datetime` field and a "
        "field over an Enum of `str` values still read it."
    ) in FLAT_PAGE

    with pytest.warns(RemovedInProtean021Warning, match="`strict`"):

        class Shirt(Aggregate):
            model_config = {"strict": True}
            size: _StrSize | None = field(choices=[_StrSize.SMALL], default=None)
            number: _IntSize | None = field(choices=[_IntSize.SMALL], default=None)

    with _domain_of(Shirt):
        assert Shirt(size="S").size is _StrSize.SMALL
        with pytest.raises(ValidationError) as exc:
            Shirt(number="1")

    assert list(exc.value.messages) == ["number"]


def test_a_changed_unique_value_is_not_checked_on_the_memory_database():
    assert "they store both records" in FLAT_PAGE

    class Member(Aggregate):
        email: str = field(unique=True, max_length=50)

    with _domain_of(Member) as domain:
        repo = domain.repository_for(Member)
        repo.add(Member(email="a@example.com"))
        second = Member(email="b@example.com")
        repo.add(second)

        with pytest.raises(ValidationError) as exc:
            repo.add(Member(email="a@example.com"))
        with (
            pytest.warns(RemovedInProtean020Warning),
            pytest.raises(ValidationError) as update_exc,
        ):
            repo.query.filter(id=second.id).update(email="a@example.com")

        loaded = repo.get(second.id)
        loaded.email = "a@example.com"
        repo.add(loaded)
        stored = repo.query.filter(email="a@example.com").all()

    assert list(exc.value.messages) == ["email"]
    assert list(update_exc.value.messages) == ["email"]
    assert len(stored.items) == 2


def test_a_changed_unique_value_object_is_checked_on_the_memory_database():
    assert (
        "Protean checks the value, and the save raises `ValidationError` on every "
        "provider."
    ) in FLAT_PAGE

    class Seat(ValueObject):
        row: str = field(max_length=5)
        number: int

    class Ticket(Aggregate):
        seat: Seat = field(unique=True)

    with _domain_of(Seat, Ticket) as domain:
        repo = domain.repository_for(Ticket)
        repo.add(Ticket(seat=Seat(row="A", number=1)))
        second = Ticket(seat=Seat(row="A", number=2))
        repo.add(second)

        loaded = repo.get(second.id)
        loaded.seat = Seat(row="A", number=1)
        with pytest.raises(ValidationError) as exc:
            repo.add(loaded)
        stored_seat = repo.get(second.id).seat

    assert list(exc.value.messages) == ["seat"]
    assert stored_seat == Seat(row="A", number=2)


def _refuse_with(text):
    def validator(value):
        raise ValueError(text)

    return validator


def test_the_fields_that_report_every_failing_validator():
    assert (
        "A field built with `Reference(...)` and a child entity field run every "
        "validator and report each failure."
    ) in FLAT_PAGE
    both = [_refuse_with("one"), _refuse_with("two")]

    class Address(ValueObject):
        city: str = "Pune"

    class Author(Aggregate):
        name: str = "Ada"

    class Page(Entity, part_of="Book"):
        number: int = 1

    class Book(Aggregate):
        author = Reference(Author, validators=both)
        pages: list[Page] = field(default_factory=list, validators=both)
        annotated: Address | None = field(default=None, validators=both)
        title: str | None = field(default=None, validators=both)

    values = {
        "author": (Author, ["one", "two"]),
        "pages": (lambda: [Page()], ["one", "two"]),
        "annotated": (Address, ["one"]),
        "title": (lambda: "Notes", ["one"]),
    }
    with _domain_of(Address, Author, Page, Book):
        for name, (make, expected) in values.items():
            # With `pages` left out, its validators still see the empty list.
            given = {name: make()}
            with pytest.raises(ValidationError) as exc:
                Book(**given)
            assert exc.value.messages[name] == expected, name
