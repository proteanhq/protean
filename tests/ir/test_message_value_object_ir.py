"""IR and schemas for a ``ValueObject`` field on a command or event.

A command or event turns its ``ValueObject`` fields into plain resolved fields
typed by the value object class. The IR records each one as a ``value_object``
field with the value object's FQN as ``target``, the kind and target an
aggregate's ``ValueObject`` field gets, and a value object that only messages
hold joins the message's aggregate cluster. A value object's own single-value
field gets the same entry.
"""

import copy
import re
from typing import Annotated

import fastavro
import jsonschema
import pytest
from pydantic import Field

from protean._deprecation import RemovedInProtean020Warning
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.domain import Domain
from protean.fields import Custom, Dict, Float, Identifier, List, String, ValueObject
from protean.ir import load_schema
from protean.ir.diff import classify_changes, diff_ir
from protean.ir.generators.avro import generate_avro_schema
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import _build_flat_elements, generate_element_schema
from protean.ir.generators.schema_writer import write_schemas
from protean.utils import fqn


class Addr(BaseValueObject):
    city = String(max_length=50, required=True)


class Shared(BaseValueObject):
    zone = String(max_length=10)


class Pinned(BaseValueObject):
    code = String(max_length=10)


class Acct(BaseAggregate):
    acct_id = Identifier(identifier=True)
    name = String()


class Other(BaseAggregate):
    other_id = Identifier(identifier=True)
    shared = ValueObject(Shared)


class Moved(BaseEvent):
    acct_id = Identifier()
    addr = ValueObject(Addr)
    home = ValueObject(Addr, required=True)
    shared = ValueObject(Shared)
    pinned = ValueObject(Pinned)
    note = String()
    addrs = List(content_type=ValueObject(Addr))


class Relocated(BaseEvent):
    acct_id = Identifier()
    addr: ValueObject(Addr)
    home: Addr


class Move(BaseCommand):
    acct_id = Identifier()
    addr = ValueObject(Addr)
    home = ValueObject(Addr, required=True)


class Relocate(BaseCommand):
    acct_id = Identifier()
    addr: ValueObject(Addr)
    home: Addr


class AcctView(BaseProjection):
    acct_id = Identifier(identifier=True)


class FindByAddr(BaseQuery):
    addr = ValueObject(Addr)


@pytest.fixture
def flat(test_domain):
    # Addr is registered without ``part_of`` and no aggregate field holds it,
    # so only the messages place it in a cluster.
    test_domain.register(Addr)
    test_domain.register(Shared)
    test_domain.register(Pinned, part_of=Other)
    test_domain.register(Acct)
    test_domain.register(Other)
    test_domain.register(Moved, part_of=Acct)
    test_domain.register(Relocated, part_of=Acct)
    test_domain.register(Move, part_of=Acct)
    test_domain.register(Relocate, part_of=Acct)
    test_domain.register(AcctView)
    test_domain.register(FindByAddr, part_of=AcctView)
    test_domain.init(traverse=False)
    ir = test_domain.to_ir()
    return ir, _build_flat_elements(ir)


def _fields(index, cls):
    return index[fqn(cls)]["fields"]


class TestIRField:
    @pytest.mark.parametrize("message", [Moved, Move], ids=["event", "command"])
    def test_value_object_field_is_a_value_object_entry(self, flat, message):
        _, index = flat
        assert _fields(index, message)["addr"] == {
            "kind": "value_object",
            "target": fqn(Addr),
        }

    @pytest.mark.parametrize("message", [Moved, Move], ids=["event", "command"])
    def test_required_value_object_field_is_required(self, flat, message):
        _, index = flat
        assert _fields(index, message)["home"] == {
            "kind": "value_object",
            "required": True,
            "target": fqn(Addr),
        }

    @pytest.mark.parametrize("message", [Relocated, Relocate], ids=["event", "command"])
    def test_annotation_form_is_a_value_object_entry(self, flat, message):
        _, index = flat
        assert _fields(index, message)["addr"] == {
            "kind": "value_object",
            "target": fqn(Addr),
        }

    @pytest.mark.parametrize("message", [Relocated, Relocate], ids=["event", "command"])
    def test_bare_annotation_is_a_value_object_entry(self, flat, message):
        _, index = flat
        assert _fields(index, message)["home"] == {
            "kind": "value_object",
            "required": True,
            "target": fqn(Addr),
        }

    def test_plain_string_field_stays_standard(self, flat):
        _, index = flat
        assert _fields(index, Moved)["note"] == {
            "kind": "standard",
            "max_length": 255,
            "type": "String",
        }

    def test_list_of_value_objects_keeps_its_list_entry(self, flat):
        _, index = flat
        assert _fields(index, Moved)["addrs"] == {
            "content_type": "Addr",
            "default": "<callable>",
            "kind": "list",
            "type": "List",
        }

    def test_query_value_object_field_keeps_its_entry(self, flat):
        ir, _ = flat
        queries = ir["projections"][fqn(AcctView)]["queries"]
        assert queries[fqn(FindByAddr)]["fields"]["addr"] == {
            "kind": "standard",
            "type": "String",
        }

    def test_ir_validates_against_the_bundled_schema(self, flat):
        ir, _ = flat
        jsonschema.validate(ir, load_schema())


class Either(BaseEvent):
    acct_id = Identifier()
    either: Addr | str


class WithMetadata(BaseEvent):
    acct_id = Identifier()
    either: Addr | str
    described: Annotated[Addr, Field(description="Where to")]
    marked = Custom(Addr, deprecated={"since": "0.18"})
    preset: Addr | None = Addr(city="Pune")


class TestIRFieldMetadata:
    @pytest.fixture
    def fields(self, test_domain):
        test_domain.register(Addr)
        test_domain.register(Acct)
        test_domain.register(WithMetadata, part_of=Acct)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        return _fields(_build_flat_elements(ir), WithMetadata)

    def test_union_with_another_type_keeps_its_standard_entry(self, fields):
        assert fields["either"]["kind"] == "standard"

    def test_union_with_another_type_does_not_place_the_value_object(self, test_domain):
        test_domain.register(Addr)
        test_domain.register(Acct)
        test_domain.register(Either, part_of=Acct)
        test_domain.init(traverse=False)
        assert test_domain.to_ir()["clusters"][fqn(Acct)]["value_objects"] == {}

    def test_description_is_kept(self, fields):
        assert fields["described"] == {
            "description": "Where to",
            "kind": "value_object",
            "required": True,
            "target": fqn(Addr),
        }

    def test_deprecation_is_kept(self, fields):
        assert fields["marked"] == {
            "deprecated": {"since": "0.18"},
            "kind": "value_object",
            "target": fqn(Addr),
        }

    def test_default_is_kept(self, fields):
        assert fields["preset"] == {
            "default": {"city": "Pune"},
            "kind": "value_object",
            "target": fqn(Addr),
        }


class TestCluster:
    def test_message_only_value_object_joins_the_message_cluster(self, flat):
        ir, index = flat
        assert list(ir["clusters"][fqn(Acct)]["value_objects"]) == [fqn(Addr)]
        assert set(index[fqn(Addr)]["fields"]) == {"city"}

    def test_value_object_an_aggregate_holds_stays_in_that_cluster(self, flat):
        ir, _ = flat
        assert fqn(Shared) in ir["clusters"][fqn(Other)]["value_objects"]
        assert fqn(Shared) not in ir["clusters"][fqn(Acct)]["value_objects"]

    def test_part_of_value_object_stays_in_its_declared_cluster(self, flat):
        ir, _ = flat
        assert fqn(Pinned) in ir["clusters"][fqn(Other)]["value_objects"]
        assert fqn(Pinned) not in ir["clusters"][fqn(Acct)]["value_objects"]


class Tagged(BaseValueObject):
    tags = List(content_type=String)


class Left(BaseAggregate):
    left_id = Identifier(identifier=True)


class Right(BaseAggregate):
    right_id = Identifier(identifier=True)


class LeftMoved(BaseEvent):
    left_id = Identifier()
    tagged = ValueObject(Tagged)


class TagRight(BaseCommand):
    right_id = Identifier()
    tagged = ValueObject(Tagged)


class Tagging(BaseEvent):
    tagged = ValueObject(Tagged)


class LeftTagged(Tagging):
    left_id = Identifier()


class TestClusterOrder:
    def test_command_is_scanned_before_an_event(self, test_domain):
        # The event registers first, but commands are scanned before events.
        test_domain.register(Tagged)
        test_domain.register(Left)
        test_domain.register(Right)
        test_domain.register(LeftMoved, part_of=Left)
        test_domain.register(TagRight, part_of=Right)
        test_domain.init(traverse=False)
        clusters = test_domain.to_ir()["clusters"]
        assert list(clusters[fqn(Right)]["value_objects"]) == [fqn(Tagged)]
        assert list(clusters[fqn(Left)]["value_objects"]) == []

    def test_abstract_base_event_does_not_hide_its_subclass_cluster(self, test_domain):
        # The abstract base registers first and has no aggregate. The value
        # object must still join the cluster of the concrete subclass.
        test_domain.register(Tagged)
        test_domain.register(Left)
        test_domain.register(Tagging, abstract=True)
        test_domain.register(LeftTagged, part_of=Left)
        test_domain.init(traverse=False)
        clusters = test_domain.to_ir()["clusters"]
        assert list(clusters[fqn(Left)]["value_objects"]) == [fqn(Tagged)]


class TestDiagnostics:
    def test_mutable_field_on_a_message_only_value_object_is_reported(
        self, test_domain
    ):
        test_domain.register(Tagged)
        test_domain.register(Left)
        test_domain.register(LeftMoved, part_of=Left)
        test_domain.init(traverse=False)
        findings = [
            (d["element"], d["field"])
            for d in test_domain.to_ir()["diagnostics"]
            if d["code"] == "VALUE_OBJECT_MUTABLE_FIELD"
        ]
        assert findings == [(fqn(Tagged), "tags")]


class TestJsonSchema:
    def test_value_object_field_refers_to_the_value_object(self, flat):
        _, index = flat
        schema = generate_element_schema(index[fqn(Moved)], all_elements=index)
        assert schema["properties"]["addr"]["anyOf"][0] == {
            "$ref": f"#/$defs/{fqn(Addr)}"
        }
        assert schema["properties"]["home"] == {"$ref": f"#/$defs/{fqn(Addr)}"}
        assert set(schema["$defs"][fqn(Addr)]["properties"]) == {"city"}


class TestAvro:
    def _field_type(self, schema, name):
        return next(f for f in schema["fields"] if f["name"] == name)["type"]

    def test_value_object_field_is_the_value_object_record(self, flat):
        _, index = flat
        schema = generate_avro_schema(index[fqn(Moved)], all_elements=index)
        null, record = self._field_type(schema, "addr")
        assert null == "null"
        assert record["type"] == "record"
        assert record["name"] == "Addr"
        assert record["fields"] == [{"name": "city", "type": "string"}]
        # ``home`` sorts after ``addr``, so it refers to the record by full name.
        assert self._field_type(schema, "home") == f"{record['namespace']}.Addr"
        fastavro.parse_schema(schema)


class TestProtobuf:
    def test_value_object_field_is_the_value_object_message(self, flat):
        _, index = flat
        with pytest.warns(RemovedInProtean020Warning):
            text = generate_proto_schema(index[fqn(Moved)], all_elements=index)
        assert re.search(r"^  optional Addr addr = \d+;$", text, re.MULTILINE)
        assert re.search(r"^  Addr home = \d+;$", text, re.MULTILINE)
        assert text.count("message Addr {") == 1

    def test_written_event_imports_the_value_object_file(self, flat, tmp_path):
        ir, _ = flat
        written = write_schemas(ir, tmp_path, fmt="protobuf")
        moved = next(p for p in written if p.name == "Moved.v1.proto")
        addr = next(p for p in written if p.name == "Addr.v1.proto")
        text = moved.read_text()
        package = re.search(r"^package (\S+);$", addr.read_text(), re.MULTILINE)
        relative = addr.relative_to(tmp_path / "schemas").as_posix()
        assert f'import "{relative}";' in text
        assert f"  optional .{package.group(1)}.Addr addr = " in text
        assert "message Addr {" not in text


class TestCompatibility:
    @staticmethod
    def _build(addr_fields, *, held_by_aggregate):
        domain = Domain(name="Book")
        addr = domain.value_object(
            type("Addr", (), {"__module__": "book", **addr_fields})
        )
        acct_fields = {"__module__": "book", "acct_id": Identifier(identifier=True)}
        if held_by_aggregate:
            acct_fields["addr"] = ValueObject(addr)
        acct = domain.aggregate(type("Acct", (), acct_fields))
        domain.event(
            type(
                "Moved",
                (),
                {
                    "__module__": "book",
                    "acct_id": Identifier(),
                    "addr": ValueObject(addr),
                },
            ),
            part_of=acct,
        )
        domain.init(traverse=False)
        return domain.to_ir()

    def _value_object_changes(self, held_by_aggregate):
        left = self._build({"city": String()}, held_by_aggregate=held_by_aggregate)
        right = self._build(
            {"town": String(renamed_from="city")},
            held_by_aggregate=held_by_aggregate,
        )
        report = classify_changes(diff_ir(left, right), left, right)
        return sorted(
            (c.element_fqn, c.change_type, c.field_name, c.severity)
            for c in report.breaking_changes + report.safe_changes
            if c.element_fqn == "book.Addr"
        )

    @pytest.mark.no_test_domain
    def test_rename_on_a_message_only_value_object_is_reported(self):
        changes = self._value_object_changes(held_by_aggregate=False)
        assert changes == [("book.Addr", "field_renamed", None, "safe")]
        assert changes == self._value_object_changes(held_by_aggregate=True)


def _clusters_holding(ir, vo_cls):
    return [
        agg_fqn
        for agg_fqn, cluster in ir["clusters"].items()
        if fqn(vo_cls) in cluster["value_objects"]
    ]


class Bin(BaseValueObject):
    label = String()


class Crate(BaseValueObject):
    label = String()


class SortBins(BaseCommand):
    acct_id = Identifier()
    bins = Dict(value_type=ValueObject(Bin))


class CratesPacked(BaseEvent):
    acct_id = Identifier()
    crates = Dict(value_type=ValueObject(Crate))


class Buyer(BaseAggregate):
    buyer_id = Identifier(identifier=True)


class Seller(BaseAggregate):
    seller_id = Identifier(identifier=True)


class PackBuyerBins(BaseCommand):
    buyer_id = Identifier()
    bins = Dict(value_type=ValueObject(Bin))


class SellerBinned(BaseEvent):
    seller_id = Identifier()
    bin = ValueObject(Bin)


class BuyerBinsPacked(BaseEvent):
    buyer_id = Identifier()
    bins = Dict(value_type=ValueObject(Bin))


class BinSeller(BaseCommand):
    seller_id = Identifier()
    bin = ValueObject(Bin)


class TestMessageDictCluster:
    def test_command_and_event_dict_value_objects_join_the_message_cluster(
        self, test_domain
    ):
        test_domain.register(Bin)
        test_domain.register(Crate)
        test_domain.register(Acct)
        test_domain.register(SortBins, part_of=Acct)
        test_domain.register(CratesPacked, part_of=Acct)
        test_domain.init(traverse=False)
        cluster = test_domain.to_ir()["clusters"][fqn(Acct)]
        assert list(cluster["value_objects"]) == [fqn(Bin), fqn(Crate)]

    def test_dict_and_single_value_fields_share_one_pass(self, test_domain):
        # A separate single-value pass before the dict pass would place Bin
        # with the Seller event instead of the earlier Buyer command.
        test_domain.register(Bin)
        test_domain.register(Buyer)
        test_domain.register(PackBuyerBins, part_of=Buyer)
        test_domain.register(Seller)
        test_domain.register(SellerBinned, part_of=Seller)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Bin) == [fqn(Buyer)]

    def test_command_single_value_field_wins_over_an_earlier_event_dict(
        self, test_domain
    ):
        # A dict pass before the single-value pass, or one pass in registration
        # order across commands and events, would place Bin with Buyer.
        test_domain.register(Bin)
        test_domain.register(Buyer)
        test_domain.register(BuyerBinsPacked, part_of=Buyer)
        test_domain.register(Seller)
        test_domain.register(BinSeller, part_of=Seller)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Bin) == [fqn(Seller)]


class Geo(BaseValueObject):
    lat = Float()


class Place(BaseValueObject):
    geo = ValueObject(Geo)


class Spot(BaseValueObject):
    geo: Geo | None = None


class Pin(BaseValueObject):
    geo = ValueObject(Geo, required=True)


class Far(BaseValueObject):
    lat = Float()


class Loose(BaseValueObject):
    geo: Far | str | None = None


class Atlas(BaseAggregate):
    atlas_id = Identifier(identifier=True)
    place = ValueObject(Place)
    spot = ValueObject(Spot)
    pin = ValueObject(Pin)
    loose = ValueObject(Loose)


class Mapped(BaseEvent):
    acct_id = Identifier()
    place = ValueObject(Place)
    spot = ValueObject(Spot)
    pin = ValueObject(Pin)


class TestValueObjectField:
    @pytest.fixture
    def held_by_aggregate(self, test_domain):
        for vo_cls in (Geo, Place, Spot, Pin, Far, Loose):
            test_domain.register(vo_cls)
        test_domain.register(Atlas)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        return ir, _build_flat_elements(ir)

    @pytest.fixture
    def held_by_event(self, test_domain):
        for vo_cls in (Geo, Place, Spot, Pin):
            test_domain.register(vo_cls)
        test_domain.register(Acct)
        test_domain.register(Mapped, part_of=Acct)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        return ir, _build_flat_elements(ir)

    @pytest.mark.parametrize("holder", [Place, Spot], ids=["field", "annotation"])
    def test_held_by_an_aggregate(self, held_by_aggregate, holder):
        _, index = held_by_aggregate
        assert _fields(index, holder)["geo"] == {
            "kind": "value_object",
            "target": fqn(Geo),
        }

    @pytest.mark.parametrize("holder", [Place, Spot], ids=["field", "annotation"])
    def test_held_by_an_event(self, held_by_event, holder):
        _, index = held_by_event
        assert _fields(index, holder)["geo"] == {
            "kind": "value_object",
            "target": fqn(Geo),
        }

    def test_required_field_is_required(self, held_by_aggregate):
        _, index = held_by_aggregate
        assert _fields(index, Pin)["geo"] == {
            "kind": "value_object",
            "required": True,
            "target": fqn(Geo),
        }

    def test_value_object_an_aggregate_holds_places_its_nested_value_object(
        self, held_by_aggregate
    ):
        assert _clusters_holding(held_by_aggregate[0], Geo) == [fqn(Atlas)]

    def test_value_object_an_event_holds_places_its_nested_value_object(
        self, held_by_event
    ):
        assert _clusters_holding(held_by_event[0], Geo) == [fqn(Acct)]

    def test_union_with_another_type_keeps_its_string_entry(self, held_by_aggregate):
        ir, index = held_by_aggregate
        assert _fields(index, Loose)["geo"] == {"kind": "standard", "type": "String"}
        assert _clusters_holding(ir, Far) == []

    def test_diff_from_a_string_entry_is_a_breaking_type_change(
        self, held_by_aggregate
    ):
        right, _ = held_by_aggregate
        left = copy.deepcopy(right)
        cluster = left["clusters"][fqn(Atlas)]
        cluster["value_objects"][fqn(Place)]["fields"]["geo"] = {
            "kind": "standard",
            "type": "String",
        }
        report = classify_changes(diff_ir(left, right), left, right)
        assert [
            (c.element_fqn, c.change_type, c.field_name)
            for c in report.breaking_changes
            if c.element_fqn == fqn(Place)
        ] == [(fqn(Place), "field_type_changed", "geo")]


class Leaf(BaseValueObject):
    name = String()


class Branch(BaseValueObject):
    leaf = ValueObject(Leaf)


class Grove(BaseAggregate):
    grove_id = Identifier(identifier=True)
    branch = ValueObject(Branch)


class Orchard(BaseAggregate):
    orchard_id = Identifier(identifier=True)
    leaf = ValueObject(Leaf)


class Plain(BaseAggregate):
    plain_id = Identifier(identifier=True)


class PlainLeafed(BaseEvent):
    plain_id = Identifier()
    leaf = ValueObject(Leaf)


class TestPlacementOrder:
    def _register_grove(self, test_domain):
        test_domain.register(Grove)
        test_domain.register(Branch)

    def test_aggregate_field_wins_over_the_walk(self, test_domain):
        self._register_grove(test_domain)
        test_domain.register(Leaf)
        test_domain.register(Orchard)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Leaf) == [fqn(Orchard)]

    def test_part_of_wins_over_the_walk(self, test_domain):
        self._register_grove(test_domain)
        test_domain.register(Plain)
        test_domain.register(Leaf, part_of=Plain)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Leaf) == [fqn(Plain)]

    def test_message_field_wins_over_the_walk(self, test_domain):
        self._register_grove(test_domain)
        test_domain.register(Leaf)
        test_domain.register(Plain)
        test_domain.register(PlainLeafed, part_of=Plain)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Leaf) == [fqn(Plain)]

    def test_part_of_wins_over_an_aggregate_field(self, test_domain):
        # Orchard registers first and holds Leaf, but Leaf declares Plain.
        test_domain.register(Orchard)
        test_domain.register(Plain)
        test_domain.register(Leaf, part_of=Plain)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Leaf) == [fqn(Plain)]
