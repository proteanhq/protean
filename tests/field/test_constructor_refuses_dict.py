"""A constructor and an assignment refuse a dict where a value object or a child entity is expected."""

from collections import UserDict
from typing import Any

import pytest
from pydantic import field_validator

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import (
    Dict,
    HasMany,
    HasOne,
    Identifier,
    List,
    String,
    ValueObjectList,
)
from protean.fields import ValueObject as ValueObjectField
from protean.utils.mixins import handle

ADDRESS_MESSAGE = (
    "Expected an Address object and got a dict. Build it with Address.from_dict(...)."
)
LINE_MESSAGE = (
    "Expected a Line object and got a dict. Build it with Line.from_dict(...)."
)
NOTE_MESSAGE = (
    "Expected a Note object and got a dict. Build it with Note.from_dict(...)."
)

OSLO = {"city": "Oslo"}


class Address(ValueObject):
    city: String(required=True)


class Place(ValueObject):
    label: String()
    address = ValueObjectField(Address)


class Store(Aggregate):
    name: String()
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class Shelf(Entity, part_of=Store):
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class Label(ValueObject):
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class MoveStore(Command, part_of=Store):
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class StoreMoved(Event, part_of=Store):
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class StoreView(Projection):
    view_id: Identifier(identifier=True)
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class FindStore(Query, part_of=StoreView):
    home = ValueObjectField(Address)
    branches: list[Address] | None = None


class StoreMove(ProcessManager, stream_categories=["test::store"]):
    store_id: Identifier()
    home: Address | None = None
    branches: list[Address] | None = None

    @handle(StoreMoved, start=True, correlate="store_id")
    def on_moved(self, event: StoreMoved) -> None: ...


class Forms(Aggregate):
    descriptor = ValueObjectField(Address)
    bare: Address | None = None
    quoted: "Address | None" = None
    items: list[Address] | None = None
    unique: set[Address] | None = None
    by_name: dict[str, Address] | None = None
    list_field: List(content_type=ValueObjectField(Address))
    typed_list: List(content_type=Address)
    typed_dict: Dict(value_type=ValueObjectField(Address))
    vo_list = ValueObjectList(content_type=ValueObjectField(Address))


class Template(ValueObject, abstract=True):
    city: String()


class AnyValue(Event, part_of=Store):
    anything: ValueObject | None = None
    template: Template | None = None


class RequiredForm(Aggregate):
    address: Address


class Note(Entity):
    text: String()


class Line(Entity):
    sku: String()


class Order(Aggregate):
    note = HasOne(Note)
    lines = HasMany(Line)


class LocatedMixin:
    home: Address | None = None
    branches: list[Address] | None = None
    _nearest: Address | None = None


class Depot(LocatedMixin, Aggregate):
    name: String()


class NamedStore(Store):
    alias: String()


class Trip(Aggregate):
    stop: Address | None = None

    @field_validator("stop", mode="before")
    @classmethod
    def _read_city_name(cls, value: Any) -> Any:
        if isinstance(value, dict) and "town" in value:
            return Address(city=value["town"])
        return value


class Notes(Aggregate):
    declared: Dict()
    typed: dict[str, Any] | None = None
    either: dict[str, Any] | list[Any] | None = None
    untyped: List()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Address,
        Place,
        Store,
        Shelf,
        Label,
        MoveStore,
        StoreMoved,
        StoreView,
        FindStore,
        StoreMove,
        Forms,
        AnyValue,
        RequiredForm,
        Order,
        Depot,
        NamedStore,
        Trip,
        Notes,
    ):
        test_domain.register(element)
    test_domain.register(Note, part_of=Order)
    test_domain.register(Line, part_of=Order)
    test_domain.init(traverse=False)


def messages_of(build) -> dict[str, list[str]]:
    with pytest.raises(ValidationError) as exc:
        build()
    return exc.value.messages


ELEMENTS = [
    (Store, {}),
    (Shelf, {}),
    (Label, {}),
    (MoveStore, {}),
    (StoreMoved, {}),
    (StoreView, {"view_id": "1"}),
    (FindStore, {}),
    (StoreMove, {}),
]
MUTABLE_ELEMENTS = [
    (Store, {}),
    (Shelf, {}),
    (StoreView, {"view_id": "1"}),
    (StoreMove, {}),
]


class TestEveryElementKind:
    @pytest.mark.parametrize("cls, values", ELEMENTS)
    def test_the_constructor_refuses_a_dict(self, cls, values):
        assert messages_of(lambda: cls(**values, home=OSLO)) == {
            "home": [ADDRESS_MESSAGE]
        }

    @pytest.mark.parametrize("cls, values", ELEMENTS)
    def test_the_constructor_refuses_a_dict_in_a_list(self, cls, values):
        assert messages_of(lambda: cls(**values, branches=[OSLO])) == {
            "branches": [f"item 0: {ADDRESS_MESSAGE}"]
        }

    @pytest.mark.parametrize("cls, values", ELEMENTS)
    def test_the_constructor_takes_the_objects(self, cls, values):
        oslo = Address(city="Oslo")

        element = cls(**values, home=oslo, branches=[oslo])

        assert element.home == oslo
        assert list(element.branches) == [oslo]

    @pytest.mark.parametrize("cls, values", ELEMENTS)
    def test_from_dict_builds_the_objects(self, cls, values):
        element = cls.from_dict({**values, "home": OSLO, "branches": [OSLO]})

        assert element.home == Address(city="Oslo")
        assert list(element.branches) == [Address(city="Oslo")]

    @pytest.mark.parametrize("cls, values", MUTABLE_ELEMENTS)
    def test_an_assignment_refuses_a_dict_and_keeps_the_old_value(self, cls, values):
        rome = Address(city="Rome")
        element = cls(**values, home=rome, branches=[rome])

        assert messages_of(lambda: setattr(element, "home", OSLO)) == {
            "home": [ADDRESS_MESSAGE]
        }
        assert messages_of(lambda: setattr(element, "branches", [rome, OSLO])) == {
            "branches": [f"item 1: {ADDRESS_MESSAGE}"]
        }
        assert element.home == rome
        assert list(element.branches) == [rome]


class TestEveryFieldForm:
    FORMS = [
        ("descriptor", OSLO, ADDRESS_MESSAGE),
        ("bare", OSLO, ADDRESS_MESSAGE),
        ("quoted", OSLO, ADDRESS_MESSAGE),
        ("items", [OSLO], f"item 0: {ADDRESS_MESSAGE}"),
        ("unique", [OSLO], f"item {OSLO}: {ADDRESS_MESSAGE}"),
        ("by_name", {"home": OSLO}, f"item 'home': {ADDRESS_MESSAGE}"),
        ("list_field", [OSLO], f"item 0: {ADDRESS_MESSAGE}"),
        ("typed_list", [OSLO], f"item 0: {ADDRESS_MESSAGE}"),
        ("typed_dict", {"home": OSLO}, f"item 'home': {ADDRESS_MESSAGE}"),
        ("vo_list", [OSLO], ADDRESS_MESSAGE),
    ]

    @pytest.mark.parametrize("name, value, message", FORMS)
    def test_the_constructor_refuses_the_dict(self, name, value, message):
        assert messages_of(lambda: Forms(**{name: value})) == {name: [message]}

    @pytest.mark.parametrize("name, value, message", FORMS)
    def test_an_assignment_refuses_the_dict(self, name, value, message):
        forms = Forms()
        before = getattr(forms, name)

        assert messages_of(lambda: setattr(forms, name, value)) == {name: [message]}
        assert getattr(forms, name) == before

    def test_a_required_annotation_refuses_the_dict(self):
        assert messages_of(lambda: RequiredForm(address=OSLO)) == {
            "address": [ADDRESS_MESSAGE]
        }

    def test_an_empty_dict_is_refused_as_any_other_dict(self):
        assert messages_of(lambda: Forms(descriptor={}))["descriptor"] == [
            ADDRESS_MESSAGE
        ]

    def test_each_dict_in_a_list_is_named(self):
        rome = Address(city="Rome")

        assert messages_of(lambda: Forms(items=[OSLO, rome, OSLO])) == {
            "items": [f"item 0: {ADDRESS_MESSAGE}", f"item 2: {ADDRESS_MESSAGE}"]
        }

    def test_a_mapping_that_is_not_a_dict_is_refused(self):
        assert messages_of(lambda: Forms(bare=UserDict(OSLO))) == {
            "bare": [
                (
                    "Expected an Address object and got a mapping. "
                    "Build it with Address.from_dict(dict(...))."
                )
            ]
        }

    @pytest.mark.parametrize("value", [3, "Oslo", Place])
    def test_a_value_of_another_type_gets_a_message_with_no_dictionary(self, value):
        message = "Input should be an instance of Address"

        assert messages_of(lambda: Forms(bare=value)) == {"bare": [message]}
        assert messages_of(lambda: Forms(items=[value])) == {
            "items": [f"item 0: {message}"]
        }

    @pytest.mark.parametrize("name", ["anything", "template"])
    def test_a_class_with_no_instances_is_not_named(self, name):
        assert messages_of(lambda: AnyValue(**{name: OSLO})) == {
            name: [
                (
                    "Expected a value object and got a dict. "
                    "Build it with from_dict(...) of its own class."
                )
            ]
        }

    def test_an_unbound_value_object_list_keys_the_error_under_entity(self):
        unbound = ValueObjectList(content_type=ValueObjectField(Address))

        assert messages_of(lambda: unbound._load([OSLO])) == {
            "_entity": [ADDRESS_MESSAGE]
        }


class TestNestedValueObjects:
    def test_the_error_names_the_field_that_receives_the_dict(self):
        assert messages_of(lambda: Place(label="a", address=OSLO)) == {
            "address": [ADDRESS_MESSAGE]
        }

    def test_replace_refuses_a_dict(self):
        place = Place(label="a", address=Address(city="Rome"))

        assert messages_of(lambda: place.replace(address=OSLO)) == {
            "address": [ADDRESS_MESSAGE]
        }

    def test_replace_takes_an_object_and_keeps_the_other_values(self):
        place = Place(label="a", address=Address(city="Rome"))

        assert place.replace(address=Address(city="Oslo")) == Place(
            label="a", address=Address(city="Oslo")
        )


class TestInheritedFields:
    @pytest.mark.parametrize("cls", [Depot, NamedStore])
    def test_the_constructor_and_an_assignment_refuse_a_dict(self, cls):
        rome = Address(city="Rome")
        element = cls(home=rome)

        assert messages_of(lambda: cls(home=OSLO)) == {"home": [ADDRESS_MESSAGE]}
        assert messages_of(lambda: cls(branches=[OSLO])) == {
            "branches": [f"item 0: {ADDRESS_MESSAGE}"]
        }
        assert messages_of(lambda: setattr(element, "home", OSLO)) == {
            "home": [ADDRESS_MESSAGE]
        }
        assert element.home == rome

    def test_a_private_name_of_a_mixin_takes_a_dict(self):
        depot = Depot(name="a")

        depot._nearest = OSLO

        assert depot._nearest == OSLO
        assert "_nearest" not in vars(Depot)


class TestBeforeValidator:
    def test_the_validator_can_build_the_object_from_a_dict(self):
        assert Trip(stop={"town": "Oslo"}).stop == Address(city="Oslo")

    def test_a_dict_that_the_validator_returns_is_refused(self):
        assert messages_of(lambda: Trip(stop=OSLO)) == {"stop": [ADDRESS_MESSAGE]}


class TestChildEntities:
    def test_the_constructor_refuses_a_dict(self):
        assert messages_of(lambda: Order(note={"text": "a"})) == {
            "note": [NOTE_MESSAGE]
        }
        assert messages_of(lambda: Order(lines=[{"sku": "a"}])) == {
            "lines": [LINE_MESSAGE]
        }

    def test_a_has_one_assignment_refuses_a_dict_and_keeps_the_child(self):
        note = Note(text="a")
        order = Order(note=note)

        assert messages_of(lambda: setattr(order, "note", {"text": "b"})) == {
            "note": [NOTE_MESSAGE]
        }
        assert order.note is note

    def test_a_list_with_one_child_and_one_dict_changes_nothing(self):
        first = Line(sku="a")
        order = Order(lines=[first])
        changes = order._temp_cache["lines"]
        before = [dict(changes.added), dict(changes.updated), dict(changes.removed)]
        assert list(before[0].values()) == [first]

        assert messages_of(
            lambda: setattr(order, "lines", [Line(sku="b"), {"sku": "c"}])
        ) == {"lines": [LINE_MESSAGE]}

        assert order.lines == [first]
        changes = order._temp_cache["lines"]
        assert [changes.added, changes.updated, changes.removed] == before

    @pytest.mark.parametrize(
        "add",
        [
            lambda order, item: order.add_lines(item),
            lambda order, item: order.lines.append(item),
            lambda order, item: order.lines.extend([item]),
            lambda order, item: order.lines.__iadd__([item]),
        ],
        ids=["add_lines", "append", "extend", "iadd"],
    )
    def test_every_way_to_add_a_child_refuses_a_dict(self, add):
        first = Line(sku="a")
        order = Order(lines=[first])

        assert messages_of(lambda: add(order, {"sku": "b"})) == {
            "lines": [LINE_MESSAGE]
        }
        assert order.lines == [first]

    def test_from_dict_builds_the_children(self):
        order = Order.from_dict({"note": {"text": "a"}, "lines": [{"sku": "b"}]})

        assert isinstance(order.note, Note)
        assert order.note.text == "a"
        assert [type(line) for line in order.lines] == [Line]
        assert order.lines[0].sku == "b"

    def test_a_value_object_from_an_entity_refuses_a_dict_for_a_child(self):
        payload_cls = value_object_from_entity(Order)
        line_cls = value_object_from_entity(Line)

        messages = messages_of(lambda: payload_cls(lines=[{"sku": "a"}]))

        assert list(messages) == ["lines"]
        assert len(messages["lines"]) == 1
        assert (
            f"Build it with {line_cls.__name__}.from_dict(...)."
            in (messages["lines"][0])
        )
        assert payload_cls.from_dict({"lines": [{"sku": "a"}]}).lines[0].sku == "a"


@pytest.mark.parametrize("name", ["declared", "typed", "either"])
def test_a_free_form_field_takes_a_dict(name):
    notes = Notes(**{name: OSLO})
    assert getattr(notes, name) == OSLO

    setattr(notes, name, {"city": "Rome"})
    assert getattr(notes, name) == {"city": "Rome"}


ADD_AN_ITEM = pytest.mark.parametrize(
    "add",
    [
        lambda items, item: items.append(item),
        lambda items, item: items.extend([item]),
        lambda items, item: items.__iadd__([item]),
    ],
    ids=["append", "extend", "iadd"],
)


@ADD_AN_ITEM
def test_an_untyped_list_takes_a_dict_added_in_place(add):
    notes = Notes(untyped=[])

    add(notes.untyped, OSLO)

    assert notes.untyped == [OSLO]


@ADD_AN_ITEM
@pytest.mark.parametrize("name", ["items", "list_field"])
def test_a_list_of_value_objects_refuses_a_dict_added_in_place(name, add):
    forms = Forms(**{name: [Address(city="Pune")]})

    assert messages_of(lambda: add(getattr(forms, name), OSLO)) == {
        name: [f"item 1: {ADDRESS_MESSAGE}"]
    }
    assert getattr(forms, name) == [Address(city="Pune")]


LATER_MESSAGE = (
    "Expected a Later object and got a dict. Build it with Later.from_dict(...)."
)


def _later() -> type:
    class Later(ValueObject):
        city: String(required=True)

    return Later


class TestATargetRegisteredLater:
    """The class that names the value object exists before the value object does."""

    AGGREGATE_FORMS = [
        ("Later | None", None, OSLO, LATER_MESSAGE),
        ("list[Later] | None", None, [OSLO], f"item 0: {LATER_MESSAGE}"),
        (list["Later"], ..., [OSLO], f"item 0: {LATER_MESSAGE}"),  # noqa: F821
        (List(content_type="Later"), ..., [OSLO], f"item 0: {LATER_MESSAGE}"),
        (None, ValueObjectField("Later"), OSLO, LATER_MESSAGE),
        (
            Dict(value_type=ValueObjectField("Later")),
            ...,
            {"home": OSLO},
            f"item 'home': {LATER_MESSAGE}",
        ),
    ]

    @staticmethod
    def _refusal(test_domain, base, annotation, default, value, **options):
        namespace: dict[str, Any] = {"__module__": __name__}
        if annotation is not None:
            namespace["__annotations__"] = {"spot": annotation}
        if default is not ...:
            namespace["spot"] = default
        owner = type("Owner", (base,), namespace)
        test_domain.register(owner, **options)
        test_domain.register(_later())
        test_domain.init(traverse=False)
        return messages_of(lambda: owner(spot=value))

    @pytest.mark.parametrize("annotation, default, value, message", AGGREGATE_FORMS)
    def test_an_aggregate_refuses_the_dict(
        self, test_domain, annotation, default, value, message
    ):
        messages = self._refusal(test_domain, Aggregate, annotation, default, value)

        assert messages == {"spot": [message]}

    @pytest.mark.parametrize("annotation, default, value, message", AGGREGATE_FORMS[:4])
    def test_a_command_refuses_the_dict(
        self, test_domain, annotation, default, value, message
    ):
        messages = self._refusal(
            test_domain, Command, annotation, default, value, part_of=Store
        )

        assert messages == {"spot": [message]}
