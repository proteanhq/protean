"""A fact event holds its child entities in plain annotated fields."""

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields import computed, field
from protean.fields.resolved import ResolvedField
from protean.ir.builder import IRBuilder
from protean.utils.reflection import declared_fields


class Geo(ValueObject):
    lat: int
    lng: int

    @computed
    def label(self) -> str:
        return f"{self.lat}/{self.lng}"


class Order(Aggregate, fact_events=True):
    name: str
    address: "Address | None" = None
    lines: list["Line"] = field(default_factory=list)


class Address(Entity, part_of=Order):
    city: str
    geo: Geo | None = None


class Line(Entity, part_of=Order):
    sku: str
    parts: list["Part"] = field(default_factory=list)


class Part(Entity, part_of=Line):
    code: str


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Geo, Order, Address, Line, Part):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def event_cls():
    return Order._fact_event_cls


@pytest.fixture
def data() -> dict:
    return {
        "id": "1",
        "name": "First",
        "address": {
            "id": "2",
            "city": "Pune",
            "geo": {"lat": 1, "lng": 2, "label": "1/2"},
        },
        "lines": [{"id": "3", "sku": "A", "parts": [{"id": "4", "code": "X"}]}],
    }


def test_each_child_field_is_an_annotated_field(event_cls):
    children = {name: declared_fields(event_cls)[name] for name in ("address", "lines")}

    assert {type(child) for child in children.values()} == {ResolvedField}


def test_the_constructor_refuses_a_dict_for_a_single_child(event_cls, data):
    with pytest.raises(ValidationError) as exc:
        event_cls(id="1", name="First", address=data["address"])

    assert list(exc.value.messages) == ["address"]


def test_the_constructor_refuses_a_dict_for_an_item_of_a_child_list(event_cls, data):
    with pytest.raises(ValidationError) as exc:
        event_cls(id="1", name="First", lines=data["lines"])

    assert list(exc.value.messages) == ["lines"]


def test_a_rebuild_builds_the_objects_of_each_child(event_cls, data):
    event = event_cls.from_dict(data, rebuild=True)

    assert isinstance(event.address, ValueObject)
    assert event.address.geo.label == "1/2"
    assert isinstance(event.lines[0], ValueObject)
    assert isinstance(event.lines[0].parts[0], ValueObject)
    assert event.lines[0].parts[0].code == "X"


def test_a_stored_fact_event_reads_back_with_its_children(test_domain):
    order = Order(
        name="First",
        address=Address(city="Pune", geo=Geo(lat=1, lng=2)),
        lines=[Line(sku="A", parts=[Part(code="X")])],
    )
    test_domain.repository_for(Order).add(order)

    [message] = test_domain.event_store.read(f"test::order-fact-{order.id}")
    event = message.to_domain_object()

    assert event.address.city == "Pune"
    assert event.address.geo.to_dict() == {"lat": 1, "lng": 2, "label": "1/2"}
    assert [line.sku for line in event.lines] == ["A"]
    assert [part.code for part in event.lines[0].parts] == ["X"]
    rebuilt = type(event).from_dict(event.payload, rebuild=True)
    assert rebuilt.payload == event.payload


def test_the_ir_names_the_kind_of_each_child_field(test_domain):
    [cluster] = IRBuilder(test_domain).build()["clusters"].values()
    [event] = [e for e in cluster["events"].values() if e.get("is_fact_event")]
    fields = event["fields"]

    assert fields["address"]["kind"] == "value_object"
    assert fields["address"]["nullable"] is True
    assert fields["address"]["fields"]["geo"]["kind"] == "value_object"
    assert fields["address"]["fields"]["geo"]["fields"]["label"] == {
        "kind": "standard",
        "required": True,
        "type": "String",
    }
    assert fields["lines"]["kind"] == "value_object_list"
    assert "nullable" not in fields["lines"]
    parts = fields["lines"]["fields"]["parts"]
    assert parts["kind"] == "value_object_list"
    assert "nullable" not in parts
    assert parts["fields"]["code"]["type"] == "String"
