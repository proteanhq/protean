"""The IR kind, type and ``nullable`` of each field form.

The builder derives a field's kind and type from what the field holds. The
annotation form and the old field functions give the same entry, on every
element kind.
"""

import datetime
import uuid
from enum import Enum, IntFlag

import jsonschema
import pytest

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.domain import Domain
from protean.fields import (
    Custom,
    Dict,
    HasMany,
    HasOne,
    Identifier,
    Status,
    String,
    Text,
    ValueObjectList,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from protean.ir import load_schema
from protean.utils import fqn


class Size(Enum):
    S = "S"
    M = "M"


class Pri(Enum):
    LOW = 1
    HIGH = 2


class OnlyZero(IntFlag):
    NONE = 0


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Addr(ValueObject):
    city: str


class Tag(ValueObject):
    label: str


class Badge(ValueObject):
    name: str


class Stop(ValueObject):
    code: str


class Pin(ValueObject):
    label: str


class Gem(ValueObject):
    cut: str


class Route(ValueObject):
    pins: set[Pin]


class Line(Entity):
    sku: str


class Parcel(Entity):
    ref: str


class Shipment(Entity):
    ref: str


class Box(Entity):
    ref: str


class Crate(Entity):
    ref: str


class Order(Aggregate):
    a_vo: Addr
    a_vol: list[Addr]
    a_vos: set[Tag]
    a_vod: dict[str, Addr]
    shipment: Shipment
    parcel: Parcel | None = None
    lines: list[Line]
    o_vo = ValueObjectField(Addr)
    o_vo_req = ValueObjectField(Addr, required=True)
    o_vol = ValueObjectList(ValueObjectField(Addr))
    o_vol_req = ValueObjectList(ValueObjectField(Addr), required=True)
    o_vol_float = ValueObjectList(content_type=float)
    o_vol_float_req = ValueObjectList(content_type=float, required=True)
    o_vod = Dict(value_type=ValueObjectField(Addr))
    o_one = HasOne(Box)
    o_many = HasMany(Crate)
    text = Text()
    ident = Identifier()
    status = Status(OrderStatus, transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]})
    pri_status = Status(Pri, transitions={Pri.LOW: [Pri.HIGH]})
    route: Route | None = None
    gems: list[Gem | None] | None = None
    maybe_strs: list[str | None]
    custom_int = Custom(int)
    u: uuid.UUID
    t: datetime.time
    d: datetime.timedelta
    b: bytes
    labels: set[str] = field(max_length=2)
    uuids: list[uuid.UUID]
    size: Size
    pri: Pri
    zero: OnlyZero
    sizes: list[Size]
    pris: dict[str, Pri]
    maybe: str | None
    defaulted: str = "x"
    plain = String()


class Placed(Event, part_of=Order):
    a_vol: list[Addr]
    a_vod: dict[str, Addr]
    badges: set[Badge]
    stops: list[Stop]


class Place(Command, part_of=Order):
    a_vol: list[Addr]
    a_vod: dict[str, Addr]


@pytest.fixture(scope="module")
def ir():
    domain = Domain(name="Field Kinds")
    try:
        for cls in (Addr, Tag, Badge, Stop, Pin, Gem, Route, Order, Placed, Place):
            domain.register(cls)
        for cls in (Line, Parcel, Shipment, Box, Crate):
            domain.register(cls, part_of=Order)
        domain.init(traverse=False)
        return domain.to_ir()
    finally:
        domain.close()


@pytest.fixture(scope="module")
def cluster(ir):
    return ir["clusters"][fqn(Order)]


@pytest.fixture(scope="module")
def fields(cluster):
    return cluster["aggregate"]["fields"]


@pytest.mark.no_test_domain
class TestTheIRValidates:
    def test_the_ir_names_version_0_5_0(self, ir):
        assert ir["ir_version"] == "0.5.0"
        assert ir["$schema"] == (
            "https://docs.proteanhq.com/assets/ir/v0.5.0/schema.json"
        )

    def test_the_ir_validates_against_the_bundled_schema(self, ir):
        jsonschema.validate(ir, load_schema())


@pytest.mark.no_test_domain
class TestKinds:
    @pytest.mark.parametrize(
        ("name", "kind", "target"),
        [
            ("a_vo", "value_object", Addr),
            ("o_vo", "value_object", Addr),
            ("a_vol", "value_object_list", Addr),
            ("o_vol", "value_object_list", Addr),
            ("a_vos", "value_object_set", Tag),
            ("a_vod", "value_object_dict", Addr),
            ("o_vod", "value_object_dict", Addr),
            ("shipment", "has_one", Shipment),
            ("o_one", "has_one", Box),
            ("lines", "has_many", Line),
            ("o_many", "has_many", Crate),
        ],
    )
    def test_kind_and_target(self, fields, name, kind, target):
        assert fields[name]["kind"] == kind
        assert fields[name]["target"] == fqn(target)

    @pytest.mark.parametrize("name", ["a_vol", "o_vol", "a_vos", "a_vod", "o_vod"])
    def test_value_object_collection_has_a_content_type_and_no_type(self, fields, name):
        expected = "Tag" if name == "a_vos" else "Addr"
        assert fields[name]["content_type"] == expected
        assert "type" not in fields[name]

    def test_a_required_scalar_value_object_list_is_a_required_list(self, fields):
        assert fields["o_vol_float_req"] == {
            "kind": "standard",
            "type": "List",
            "content_type": "Float",
            "required": True,
        }

    def test_a_required_value_object_list_has_no_required_key(self, fields):
        assert "required" not in fields["o_vol_req"]

    def test_a_list_of_optional_value_objects_holds_the_value_object(
        self, fields, cluster
    ):
        assert fields["gems"] == {
            "kind": "value_object_list",
            "content_type": "Gem",
            "content_nullable": True,
            "target": fqn(Gem),
            "nullable": True,
        }
        assert fqn(Gem) in cluster["value_objects"]

    def test_a_list_of_optional_scalars_names_the_scalar(self, fields):
        assert fields["maybe_strs"]["content_type"] == "String"

    def test_scalar_value_object_list_is_a_standard_list(self, fields):
        assert fields["o_vol_float"] == {
            "kind": "standard",
            "type": "List",
            "content_type": "Float",
            "nullable": True,
        }

    @pytest.mark.parametrize("message", [Placed, Place], ids=["event", "command"])
    @pytest.mark.parametrize("name", ["a_vol", "a_vod"])
    def test_a_message_collection_matches_the_aggregate(
        self, cluster, fields, message, name
    ):
        section = "events" if message is Placed else "commands"
        entry = cluster[section][fqn(message)]["fields"][name]
        assert entry == fields[name]


@pytest.mark.no_test_domain
class TestOldFieldFunctions:
    @pytest.mark.parametrize(
        ("name", "ir_type"),
        [
            ("text", "String"),
            ("ident", "String"),
            ("status", "String"),
            ("pri_status", "Integer"),
            ("custom_int", "Integer"),
        ],
    )
    def test_kind_is_standard_with_the_value_type(self, fields, name, ir_type):
        assert fields[name]["kind"] == "standard"
        assert fields[name]["type"] == ir_type

    def test_status_keeps_choices_and_transitions(self, fields):
        assert fields["status"]["choices"] == ["DRAFT", "PLACED"]
        assert fields["status"]["transitions"] == {"DRAFT": ["PLACED"]}

    def test_an_integer_status_keeps_integer_choices_and_transitions(self, fields):
        assert fields["pri_status"]["choices"] == [1, 2]
        assert fields["pri_status"]["transitions"] == {1: [2]}

    def test_non_identity_identifier_has_no_identifier_key(self, fields):
        assert "identifier" not in fields["ident"]


@pytest.mark.no_test_domain
class TestTypes:
    @pytest.mark.parametrize(
        ("name", "ir_type"),
        [
            ("u", "UUID"),
            ("t", "Time"),
            ("d", "Duration"),
            ("b", "Bytes"),
            ("size", "String"),
            ("pri", "Integer"),
            ("zero", "Integer"),
        ],
    )
    def test_scalar_type(self, fields, name, ir_type):
        assert fields[name]["kind"] == "standard"
        assert fields[name]["type"] == ir_type

    @pytest.mark.parametrize(
        ("name", "ir_type", "content_type"),
        [
            ("labels", "Set", "String"),
            ("uuids", "List", "UUID"),
            ("sizes", "List", "String"),
            ("pris", "Dict", "Integer"),
        ],
    )
    def test_collection_content_type(self, fields, name, ir_type, content_type):
        assert fields[name]["kind"] == "standard"
        assert fields[name]["type"] == ir_type
        assert fields[name]["content_type"] == content_type


@pytest.mark.no_test_domain
class TestNullable:
    @pytest.mark.parametrize(
        "name",
        ["maybe", "plain", "o_vo", "o_one", "parcel", "o_vol", "text", "ident"],
    )
    def test_a_field_that_accepts_none_is_nullable(self, fields, name):
        assert fields[name]["nullable"] is True

    @pytest.mark.parametrize(
        "name",
        [
            "defaulted",
            "shipment",
            "o_vol_req",
            "o_vo_req",
            "lines",
            "o_many",
            "id",
            "u",
        ],
    )
    def test_a_field_that_rejects_none_has_no_key(self, fields, name):
        assert "nullable" not in fields[name]

    def test_the_child_reference_has_no_key(self, cluster):
        reference = cluster["entities"][fqn(Line)]["fields"]["order"]
        assert reference["kind"] == "reference"
        assert "nullable" not in reference


@pytest.mark.no_test_domain
class TestCluster:
    def test_list_and_set_items_join_the_cluster(self, ir, cluster):
        assert {fqn(Addr), fqn(Tag), fqn(Badge)} <= set(cluster["value_objects"])
        assert "value_objects" not in ir

    def test_a_value_object_held_only_by_an_event_list_joins_the_cluster(self, cluster):
        assert fqn(Stop) in cluster["value_objects"]

    def test_a_value_object_held_only_by_a_nested_set_joins_the_cluster(self, cluster):
        assert fqn(Pin) in cluster["value_objects"]


@pytest.mark.no_test_domain
class TestSchemaRejectsTheOldShapes:
    @staticmethod
    def _with(ir, entry):
        document = {**ir, "clusters": {**ir["clusters"]}}
        order = dict(document["clusters"][fqn(Order)])
        aggregate = dict(order["aggregate"])
        aggregate["fields"] = {**aggregate["fields"], "probe": entry}
        order["aggregate"] = aggregate
        document["clusters"][fqn(Order)] = order
        return document

    def test_the_probe_passes_with_a_valid_entry(self, ir):
        entry = {"kind": "standard", "type": "String"}
        jsonschema.validate(self._with(ir, entry), load_schema())

    @pytest.mark.parametrize(
        "entry",
        [
            {"kind": "text", "type": "Text"},
            {"kind": "identifier", "type": "Identifier"},
            {"kind": "list", "type": "List"},
            {"kind": "dict", "type": "Dict"},
            {"kind": "status", "type": "Status"},
            {"kind": "custom", "type": "String"},
            {"kind": "standard", "type": "Text"},
            {"kind": "standard", "type": "Identifier"},
            {"kind": "standard", "type": "Status"},
            {"kind": "standard", "type": "String", "nullable": False},
        ],
        ids=[
            "kind-text",
            "kind-identifier",
            "kind-list",
            "kind-dict",
            "kind-status",
            "kind-custom",
            "type-text",
            "type-identifier",
            "type-status",
            "nullable-false",
        ],
    )
    def test_old_entry_fails(self, ir, entry):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(self._with(ir, entry), load_schema())

    def test_integer_status_with_transitions_validates(self, ir):
        entry = {
            "kind": "standard",
            "type": "Integer",
            "choices": [1, 2],
            "transitions": {"1": [2]},
        }
        jsonschema.validate(self._with(ir, entry), load_schema())
