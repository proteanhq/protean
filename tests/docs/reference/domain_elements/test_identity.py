"""Each test checks one table of the identity reference page."""

import re
import uuid

import pytest

from protean import Aggregate, Domain, Event, fields
from protean.adapters.database.memory import MemoryDatabase
from protean.exceptions import (
    ConfigurationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import Reference, auto, field
from tests.docs.support import DOCS, load_example

pytestmark = pytest.mark.no_test_domain

TEXT = "9cf4ddc4-2919-4021-bd1a-c8083b5fdda7"


class Person(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Visit(Aggregate):
    person = Reference(Person)


class AutoStr(Aggregate):
    ref: str = auto(identifier=True)


class AutoInt(Aggregate):
    ref: int = auto(identifier=True)


class AutoUUID(Aggregate):
    ref: uuid.UUID = auto(identifier=True)


@pytest.fixture
def make_domain():
    """Return a function that builds a domain, and close each domain after the test."""
    domains = []

    def make(identity_type: str, *elements: type) -> Domain:
        domain = Domain(name="People", config={"identity_type": identity_type})
        domains.append(domain)
        for element in elements:
            domain.register(element)
        domain.init(traverse=False)
        return domain

    yield make

    for domain in domains:
        domain.close()


@pytest.mark.parametrize(
    ("identity_type", "element", "held", "written"),
    [
        ("string", Person, str, str),
        ("string", AutoStr, str, str),
        ("integer", Person, int, int),
        ("integer", AutoInt, int, int),
        ("uuid", Person, uuid.UUID, str),
        ("uuid", AutoUUID, uuid.UUID, str),
        ("uuid", AutoStr, str, str),
    ],
)
def test_the_python_value_and_the_written_form_of_a_generated_identity(
    make_domain, identity_type, element, held, written
):
    class Recorded(Event, part_of=element):
        ref: held

    name = "id" if element is Person else "ref"
    with make_domain(identity_type, element, Recorded).domain_context():
        instance = element()
        value = getattr(instance, name)
        event = Recorded(ref=value)

    assert type(value) is held
    assert type(instance.to_dict()[name]) is written
    assert type(event.payload["ref"]) is written
    if identity_type == "integer":
        assert int(value) > 0
    else:
        assert uuid.UUID(str(value)).version == 4


def test_a_uuid_domain_holds_the_added_id_as_a_uuid_and_writes_text():
    example = load_example("reference/domain-elements/identity/001/domain.py")

    with example.domain.domain_context():
        person = example.Person(name="Jane Doe")

    assert isinstance(person.id, uuid.UUID)
    assert isinstance(person.to_dict()["id"], str)
    assert person.to_dict()["id"] == str(person.id)


@pytest.mark.parametrize(
    ("identity_type", "element"),
    [
        ("string", AutoInt),
        ("string", AutoUUID),
        ("integer", AutoStr),
        ("integer", AutoUUID),
        ("uuid", AutoInt),
    ],
)
def test_init_refuses_an_auto_annotation_the_table_does_not_list(
    make_domain, identity_type, element
):
    with pytest.raises(ConfigurationError) as exc:
        make_domain(identity_type, element)

    assert f"the domain's `identity_type` is `{identity_type}`" in str(exc.value)


@pytest.mark.parametrize(
    ("identity_type", "passed", "expected"),
    [
        ("string", uuid.UUID(TEXT), TEXT),
        ("integer", 42, 42),
        ("integer", "42", 42),
        ("integer", "007", 7),
        ("integer", "-3", -3),
        ("uuid", TEXT, uuid.UUID(TEXT)),
        ("uuid", uuid.UUID(TEXT), uuid.UUID(TEXT)),
    ],
)
def test_a_passed_id_takes_the_form_of_the_identity_type(
    make_domain, identity_type, passed, expected
):
    with make_domain(identity_type, Person).domain_context():
        person = Person(id=passed, name="John Doe")

    assert type(person.id) is type(expected)
    assert person.id == expected


@pytest.mark.parametrize("passed", ["user-1", 42])
def test_a_uuid_domain_refuses_an_id_that_is_not_a_uuid(make_domain, passed):
    with make_domain("uuid", Person).domain_context():
        with pytest.raises(ValidationError) as exc:
            Person(id=passed, name="John Doe")

    assert set(exc.value.messages) == {"id"}


@pytest.mark.parametrize(
    "passed", ["user-1", " 5", "+5", "4_2", True, 1.5, uuid.UUID(TEXT)]
)
def test_an_integer_domain_refuses_an_id_that_is_not_an_int(make_domain, passed):
    with make_domain("integer", Person).domain_context():
        with pytest.raises(ValidationError) as exc:
            Person(id=passed, name="John Doe")

    assert set(exc.value.messages) == {"id"}


def test_get_accepts_an_int_or_its_digit_text(make_domain):
    domain = make_domain("integer", Person)

    with domain.domain_context():
        repo = domain.repository_for(Person)
        repo.add(Person(id=42, name="John Doe"))

        assert repo.get(42).name == "John Doe"
        assert repo.get("42").name == "John Doe"
        with pytest.raises(ValidationError) as exc:
            repo.get("user-1")

    assert set(exc.value.messages) == {"id"}


# The ids that each lookup matches among 7, 42 and 50, when the filter value is
# the text "042". Without the conversion, the lookup misses or raises.
CONVERTING_LOOKUPS = {
    "exact": [42],
    "gt": [50],
    "gte": [42, 50],
    "lt": [7],
    "lte": [7, 42],
    "in": [42],
    "any": [42],
    "overlap": [42],
}
LIST_LOOKUPS = ("in", "any", "overlap")

# These lookups match text, and `isnull` takes a flag.
OTHER_LOOKUPS = {
    "iexact",
    "contains",
    "icontains",
    "startswith",
    "endswith",
    "isnull",
}


@pytest.fixture
def visits(make_domain):
    domain = make_domain("integer", Person, Visit)
    with domain.domain_context():
        repo = domain.repository_for(Visit)
        for number in (7, 42, 50):
            repo.add(Visit(id=number, person_id=number))
        yield repo.query


def test_every_registered_lookup_is_sorted_into_one_group():
    assert not OTHER_LOOKUPS & set(CONVERTING_LOOKUPS)
    # Another test module can register a lookup of its own on the same class.
    built_in = {
        name
        for name, lookup in MemoryDatabase.get_lookups().items()
        if lookup.__module__.startswith("protean.")
    }
    assert OTHER_LOOKUPS | set(CONVERTING_LOOKUPS) == built_in


def test_the_page_lists_the_lookups_that_convert_digit_text():
    page = (DOCS / "reference/domain-elements/identity.md").read_text(encoding="utf-8")
    [table] = re.findall(r"^\| Lookup \|.*\n\|[-|]+\n((?:\|.*\n)+)", page, re.MULTILINE)
    named = [
        name
        for row in table.splitlines()
        for name in re.findall(r"`(\w+)`", row.split("|")[1])
    ]

    assert sorted(named) == sorted(CONVERTING_LOOKUPS)


@pytest.mark.parametrize("name", ["id", "person_id"])
@pytest.mark.parametrize(
    ("lookup", "value"),
    [
        *((lookup, "042") for lookup in CONVERTING_LOOKUPS),
        *((lookup, ["042"]) for lookup in LIST_LOOKUPS),
        *((lookup, ("042",)) for lookup in LIST_LOOKUPS),
        ("in", {"042"}),
    ],
)
def test_a_listed_lookup_converts_digit_text(visits, name, lookup, value):
    found = visits.filter(**{f"{name}__{lookup}": value}).order_by("id").all().items

    assert [visit.id for visit in found] == CONVERTING_LOOKUPS[lookup]


@pytest.mark.parametrize("name", ["id", "person_id"])
@pytest.mark.parametrize("lookup", ["iexact", "icontains", "startswith", "endswith"])
def test_a_text_lookup_keeps_digit_text(visits, name, lookup):
    assert visits.filter(**{f"{name}__{lookup}": "042"}).all().items == []


def test_get_accepts_a_uuid_or_its_text(make_domain):
    domain = make_domain("uuid", Person)

    with domain.domain_context():
        repo = domain.repository_for(Person)
        person = Person(name="John Doe")
        repo.add(person)

        assert repo.get(person.id).id == person.id
        assert repo.get(str(person.id)).id == person.id


@pytest.mark.filterwarnings("ignore:Working outside of domain context")
def test_an_id_passed_outside_a_domain_context_keeps_its_value(make_domain):
    make_domain("uuid", Person)

    assert Person(id=TEXT, name="John Doe").id == TEXT


def test_a_plain_identifier_holds_none(make_domain):
    class Order(Aggregate):
        customer_id = fields.Identifier()
        supplier_id: str | None = None

    with make_domain("string", Order).domain_context():
        order = Order()
        assert order.customer_id is None
        assert order.supplier_id is None


def test_field_generates_a_value_only_through_a_default_factory(make_domain):
    class Customer(Aggregate):
        email: str = field(identifier=True, max_length=254)

    class Order(Aggregate):
        order_id: str = field(
            identifier=True, max_length=20, default_factory=lambda: "A-1"
        )

    with make_domain("string", Customer, Order).domain_context():
        with pytest.raises(ValidationError) as exc:
            Customer()
        with pytest.raises(ValidationError) as created:
            Customer._create_new()
        assert Order().order_id == "A-1"

    assert exc.value.messages == {"email": ["is required"]}
    assert created.value.messages == {"email": ["is required"]}


def test_two_identifier_fields_are_rejected():
    with pytest.raises(NotSupportedError) as exc:

        class Order(Aggregate):
            order_id: str = auto(identifier=True)
            customer_id: str = auto(identifier=True)

    message = (
        "Multiple identifier fields found in entity Order. "
        "Only one identifier field is allowed."
    )
    assert str(exc.value) == str({"_entity": [message]})


def test_a_default_factory_does_not_satisfy_the_function_strategy():
    class Order(Aggregate):
        order_id: str = field(
            identifier=True, max_length=20, default_factory=lambda: "A-1"
        )

    domain = Domain(name="Orders", config={"identity_strategy": "function"})
    try:
        domain.register(Order)
        with pytest.raises(ConfigurationError, match="no Identity Function"):
            domain.init(traverse=False)
    finally:
        domain.close()


def test_a_function_on_an_auto_field_does_not_satisfy_the_domain_strategy():
    class Order(Aggregate):
        order_id = fields.Auto(identifier=True, identity_function=lambda: "A-1")

    domain = Domain(name="Orders", config={"identity_strategy": "function"})
    try:
        domain.register(Order)
        with pytest.raises(ConfigurationError, match="no Identity Function"):
            domain.init(traverse=False)
    finally:
        domain.close()


def test_an_identity_function_needs_the_function_strategy():
    domain = Domain(name="Orders", identity_function=lambda: "A-1")
    try:
        domain.register(Person)
        with pytest.raises(ConfigurationError, match="never calls the function"):
            domain.init(traverse=False)
    finally:
        domain.close()


def test_an_auto_field_without_any_function_raises_when_it_generates(make_domain):
    class Order(Aggregate):
        order_id: str = auto(identifier=True)

    domain = make_domain("string", Order)
    # init() refuses this strategy with no function, so set it after init().
    domain.config["identity_strategy"] = "function"

    with domain.domain_context():
        assert Order(order_id="A-1").order_id == "A-1"
        with pytest.raises(ConfigurationError, match="Identity function is invalid"):
            Order()
