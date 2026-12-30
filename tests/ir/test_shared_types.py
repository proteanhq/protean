"""Tests for the resolving helper, and for each generator that reads resolved fields."""

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import pytest
from jsonschema import validate

from protean import (
    Aggregate,
    Entity,
    Event,
    Index,
    ProcessManager,
    Projection,
    handle,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.fields import auto, field
from protean.ir import load_schema
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.catalog import build_event_catalog, generate_catalog
from protean.ir.generators.clusters import generate_cluster_diagram
from protean.ir.generators.protobuf import generate_proto_schemas
from protean.ir.generators.schema import generate_schemas
from protean.ir.generators.schema_writer import write_all_schemas, write_schemas
from protean.ir.shared_types import resolve_shared_types
from tests.field.coupons import (
    CouponCode,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
)
from tests.ir.support.shared_types import (
    Address,
    AddressMap,
    AddressSet,
    Amount,
    BareId,
    CheckedEmail,
    Code,
    CustomerId,
    DescribedOpenStatus,
    Email,
    Emails,
    MaybeText,
    Nickname,
    OpenStatus,
    OpenStatusAlias,
    OrderId,
    OrderStatus,
    Price,
    Quantity,
    QuotedAddress,
    QuotedAddressMap,
    QuotedAddressSet,
    QuotedCount,
    QuotedCountMap,
    QuotedCounts,
    QuotedMaybeAddress,
    QuotedMaybeCounts,
    QuotedStatus,
    QuotedStops,
    QuotedWholeList,
    RushOrderId,
    ShipTo,
    ShortQuotedStops,
    ShortStops,
    Status,
    Stops,
    Tags,
    WorkEmail,
    WorkOrderId,
    build_ir,
    fqn,
    has_no_spaces,
    is_company_domain,
    order_ir,
    value_field,
)

pytestmark = pytest.mark.no_test_domain


def _own_text(value: str) -> None:
    if value == "x":
        raise ValueError("Give a real value")


def _validator_names(entry: dict) -> list[str]:
    return [item["name"].rpartition(".")[2] for item in entry["validators"]]


# Each case: the shared form, and the bare form with the same type and options.
_EQUAL_FORMS = {
    "an option of the shared type": (
        (OrderId, None),
        (str, lambda: field(max_length=8)),
    ),
    "an option of each": (
        (Email, lambda: field(min_length=5)),
        (
            str,
            lambda: field(max_length=254, min_length=5, description="Contact address"),
        ),
    ),
    "an optional field": (
        (OrderId | None, lambda: None),
        (str | None, lambda: field(max_length=8, default=None)),
    ),
    "an optional shared type": ((MaybeText, None), (str | None, None)),
    "a chain": (
        (WorkOrderId, None),
        (str, lambda: field(max_length=36)),
    ),
    "a chain of three": (
        (RushOrderId, None),
        (str, lambda: field(max_length=36, description="Rush")),
    ),
    "a minimum length of the shared type": (
        (Nickname, None),
        (str, lambda: field(min_length=3)),
    ),
    "validators and messages of a chain": (
        (
            WorkEmail,
            lambda: field(validators=[_own_text], error_messages={"max_length": "Cut"}),
        ),
        (
            str,
            lambda: field(
                max_length=254,
                validators=[has_no_spaces, is_company_domain, _own_text],
                error_messages={"max_length": "Cut", "required": "Missing"},
            ),
        ),
    ),
    "a list": ((Tags, None), (list[str], None)),
    "a list with a default": (
        (Tags, lambda: field(default_factory=list)),
        (list[str], lambda: field(default_factory=list)),
    ),
    "an enum": ((Status, None), (OrderStatus, None)),
    "an enum with fewer choices": (
        (Status, lambda: field(choices=[OrderStatus.OPEN])),
        (OrderStatus, lambda: field(choices=[OrderStatus.OPEN])),
    ),
    "a chain over an enum with fewer choices": (
        (DescribedOpenStatus, None),
        (
            OrderStatus,
            lambda: field(choices=[OrderStatus.OPEN], description="Open"),
        ),
    ),
    "a value object": ((ShipTo, None), (Address, None)),
    "an optional value object": (
        (ShipTo | None, lambda: None),
        (Address | None, lambda: None),
    ),
    "a list of value objects": ((Stops, None), (list[Address], None)),
    "a chain over a list of value objects": (
        (ShortStops, None),
        (list[Address], lambda: field(max_length=3)),
    ),
    "a set of value objects": ((AddressSet, None), (set[Address], None)),
    "a dict of value objects": ((AddressMap, None), (dict[str, Address], None)),
    "a quoted value object": ((QuotedAddress, None), (Address, None)),
    "a quoted optional value object": (
        (QuotedMaybeAddress, None),
        (Address | None, None),
    ),
    "a quoted int": ((QuotedCount, None), (int, None)),
    "a quoted enum": ((QuotedStatus, None), (OrderStatus, None)),
    "a list of a quoted value object": ((QuotedStops, None), (list[Address], None)),
    "a set of a quoted value object": (
        (QuotedAddressSet, None),
        (set[Address], None),
    ),
    "a dict of a quoted value object": (
        (QuotedAddressMap, None),
        (dict[str, Address], None),
    ),
    "a list of a quoted int": ((QuotedCounts, None), (list[int], None)),
    "a dict with a quoted key and value": (
        (QuotedCountMap, None),
        (dict[str, int], None),
    ),
    "a list of a quoted optional int": (
        (QuotedMaybeCounts, None),
        (list[int | None], None),
    ),
    "a chain over a list of a quoted value object": (
        (ShortQuotedStops, None),
        (list[Address], lambda: field(max_length=3)),
    ),
    "a quoted list": (
        (QuotedWholeList, lambda: field(default_factory=list)),
        (list[Address], lambda: field(default_factory=list)),
    ),
    "a decimal bound of the field": (
        (Amount, lambda: field(min_value=Decimal("0.01"))),
        (Decimal, lambda: field(min_value=Decimal("0.01"))),
    ),
    "a decimal bound of the shared type": (
        (Price, None),
        (Decimal, lambda: field(min_value=Decimal("0.01"))),
    ),
    "an auto identifier": (
        (BareId, lambda: auto(identifier=True)),
        (str, lambda: auto(identifier=True)),
    ),
    "an auto identifier with a length": (
        (CustomerId, lambda: auto(identifier=True)),
        (str, lambda: auto(identifier=True, max_length=36)),
    ),
}


@pytest.mark.parametrize("shared, bare", _EQUAL_FORMS.values(), ids=_EQUAL_FORMS)
def test_a_resolved_field_equals_the_bare_field(shared, bare):
    resolved = value_field(resolve_shared_types(order_ir(*shared)))
    assert resolved.pop("shared_type")
    assert resolved == value_field(order_ir(*bare))


class TestResolvedField:
    def test_the_shared_type_validators_come_first_and_the_field_text_wins(self):
        ir = order_ir(
            CheckedEmail,
            lambda: field(
                validators=[_own_text], error_messages={"max_length": "Shorten it"}
            ),
        )
        recorded = value_field(ir)
        assert _validator_names(recorded) == ["_own_text"]
        assert recorded["error_messages"] == {"max_length": "Shorten it"}

        resolved = value_field(resolve_shared_types(ir))
        assert _validator_names(resolved) == [
            "has_no_spaces",
            "_own_text",
        ]
        assert resolved["error_messages"] == {
            "max_length": "Shorten it",
            "required": "Missing",
        }

    def test_a_chain_resolves_to_the_innermost_type(self):
        ir = order_ir(WorkEmail)
        section = ir["shared_types"]
        assert set(section) == {fqn(WorkEmail), fqn(CheckedEmail)}
        outer = section[fqn(WorkEmail)]
        assert outer["shared_type"] == fqn(CheckedEmail)
        assert "type" not in outer
        assert "max_length" not in outer

        resolved = value_field(resolve_shared_types(ir))
        assert resolved["shared_type"] == fqn(WorkEmail)
        assert resolved["type"] == "String"
        assert resolved["max_length"] == 254
        assert _validator_names(resolved) == [
            "has_no_spaces",
            "is_company_domain",
        ]

    def test_a_chain_records_the_choices_where_they_are_declared(self):
        ir = order_ir(DescribedOpenStatus)
        section = ir["shared_types"]
        assert section[fqn(Status)]["choices"] == ["closed", "open"]
        assert section[fqn(OpenStatus)]["choices"] == ["open"]
        assert section[fqn(OpenStatusAlias)] == {
            "name": "OpenStatusAlias",
            "shared_type": fqn(OpenStatus),
            "targets": [],
        }
        assert "choices" not in section[fqn(DescribedOpenStatus)]
        assert "choices" not in value_field(ir)

    def test_the_outer_text_of_a_chain_wins(self):
        section = {
            "app.Inner": {
                "name": "Inner",
                "type": "String",
                "error_messages": {"max_length": "inner", "required": "inner"},
                "targets": [],
            },
            "app.Outer": {
                "name": "Outer",
                "shared_type": "app.Inner",
                "error_messages": {"max_length": "outer"},
                "targets": ["app.Order"],
            },
        }
        resolved = resolve_shared_types(_flat_ir(section, "app.Outer"))
        assert _flat_field(resolved) == {
            "error_messages": {"max_length": "outer", "required": "inner"},
            "kind": "standard",
            "shared_type": "app.Outer",
            "type": "String",
        }

    def test_an_auto_identifier_takes_the_type_and_keeps_its_length(self):
        ir = order_ir(BareId, lambda: auto(identifier=True))
        assert value_field(ir)["max_length"] == 36
        assert ir["shared_types"][fqn(BareId)] == {
            "name": "BareId",
            "targets": list(ir["clusters"]),
            "type": "String",
        }
        resolved = value_field(resolve_shared_types(ir))
        assert resolved["type"] == "String"
        assert resolved["max_length"] == 36

    def test_an_items_shared_type_stays_as_written(self):
        ir = order_ir(list[CustomerId])
        recorded = value_field(ir)
        assert recorded["content_shared_type"] == fqn(CustomerId)

        resolved_ir = resolve_shared_types(ir)
        assert value_field(resolved_ir) == recorded
        assert "max_length" not in recorded
        assert resolved_ir["shared_types"][fqn(CustomerId)]["max_length"] == 36

    def test_the_item_type_of_a_shared_list_reaches_the_field(self):
        ir = order_ir(Emails)
        assert "content_shared_type" not in value_field(ir)
        resolved = value_field(resolve_shared_types(ir))
        assert resolved["content_shared_type"] == fqn(Email)
        assert resolved["content_type"] == "String"
        assert "max_length" not in resolved

    def test_a_field_with_no_shared_type_is_unchanged(self):
        class Order(Aggregate):
            order_id: OrderId = field(identifier=True)
            note: str = field(max_length=5)

        ir = build_ir(Order)
        (cluster,) = ir["clusters"].values()
        (resolved,) = resolve_shared_types(ir)["clusters"].values()
        note = cluster["aggregate"]["fields"]["note"]
        assert note == {
            "kind": "standard",
            "max_length": 5,
            "min_length": 1,
            "required": True,
            "type": "String",
        }
        assert resolved["aggregate"]["fields"]["note"] == note


def _flat_ir(section: dict, name: str) -> dict:
    fields = {"value": {"kind": "standard", "shared_type": name}}
    return {"shared_types": section, "value_objects": {"app.Held": {"fields": fields}}}


def _flat_field(ir: dict) -> dict:
    return ir["value_objects"]["app.Held"]["fields"]["value"]


class TestWholeIr:
    def test_the_input_is_not_changed(self):
        ir = order_ir(WorkEmail, lambda: field(validators=[_own_text]))
        before = copy.deepcopy(ir)
        resolved = resolve_shared_types(ir)
        assert ir == before
        resolved["shared_types"][fqn(CheckedEmail)]["validators"].clear()
        value_field(resolved)["validators"].clear()
        assert ir == before

    def test_an_ir_with_no_shared_type_comes_back_equal(self):
        ir = order_ir(str)
        assert "shared_types" not in ir
        resolved = resolve_shared_types(ir)
        assert resolved == ir
        assert resolved is not ir

    def test_a_missing_shared_type_raises_with_its_name(self):
        with pytest.raises(ValueError, match="`app.Gone`"):
            resolve_shared_types(_flat_ir({}, "app.Gone"))

    def test_a_missing_item_type_of_a_field_raises_with_its_name(self):
        ir = _flat_ir({}, "app.Gone")
        ir["value_objects"]["app.Held"]["fields"]["value"] = {
            "content_shared_type": "app.GoneItem",
            "content_type": "String",
            "kind": "list",
            "type": "List",
        }
        with pytest.raises(ValueError, match="`app.GoneItem`"):
            resolve_shared_types(ir)

    @pytest.mark.parametrize("key", ["shared_type", "content_shared_type"])
    def test_an_entry_that_no_field_uses_raises_for_a_missing_name(self, key):
        section = {"app.Unused": {"name": "Unused", "targets": [], key: "app.Gone"}}
        with pytest.raises(ValueError, match="`app.Gone`"):
            resolve_shared_types({"shared_types": section})

    def test_a_shared_type_built_from_itself_raises(self):
        section = {
            "app.A": {"name": "A", "shared_type": "app.B", "targets": []},
            "app.B": {"name": "B", "shared_type": "app.A", "targets": []},
        }
        with pytest.raises(ValueError, match="built from itself"):
            resolve_shared_types(_flat_ir(section, "app.A"))

    def test_the_fields_of_a_published_contract_resolve(self):
        ir = _placed_ir(CustomerId, Quantity)
        (contract,) = ir["contracts"]["events"]
        assert "type" not in contract["fields"]["customer_id"]
        (resolved,) = resolve_shared_types(ir)["contracts"]["events"]
        assert resolved["fields"]["customer_id"]["type"] == "String"
        assert resolved["fields"]["customer_id"]["max_length"] == 36

    @pytest.mark.parametrize("section", [None, [], "app.OrderId"])
    def test_a_section_that_is_not_a_mapping_raises(self, section):
        with pytest.raises(ValueError, match="`shared_types` section"):
            resolve_shared_types({"shared_types": section})

    @pytest.mark.parametrize("entry", [None, "String"])
    def test_an_entry_that_is_not_a_mapping_raises_with_its_name(self, entry):
        with pytest.raises(
            ValueError, match="shared type `app.Bad` in the IR must be a mapping"
        ):
            resolve_shared_types({"shared_types": {"app.Bad": entry}})

    @pytest.mark.parametrize(
        "key, value", [("validators", None), ("error_messages", ["Too long"])]
    )
    def test_an_option_of_the_wrong_shape_raises_with_its_name(self, key, value):
        entry = {"name": "Bad", "targets": [], "type": "String", key: value}
        with pytest.raises(ValueError, match=f"`{key}` of the shared type `app.Bad`"):
            resolve_shared_types({"shared_types": {"app.Bad": entry}})

    def test_a_projection_field_resolves(self):
        class Summary(Projection):
            summary_id: str = field(identifier=True, max_length=36)
            contact: Email

        ir = build_ir(Summary)
        (projection,) = ir["projections"].values()
        assert "type" not in projection["projection"]["fields"]["contact"]
        (resolved,) = resolve_shared_types(ir)["projections"].values()
        contact = resolved["projection"]["fields"]["contact"]
        assert contact["type"] == "String"
        assert contact["max_length"] == 254

    def test_a_process_manager_field_resolves(self):
        ir = _process_manager_ir(Email)
        (manager,) = ir["flows"]["process_managers"].values()
        assert "max_length" not in manager["fields"]["ship_to"]
        (resolved,) = resolve_shared_types(ir)["flows"]["process_managers"].values()
        assert resolved["fields"]["ship_to"]["type"] == "String"
        assert resolved["fields"]["ship_to"]["max_length"] == 254

    def test_an_index_on_a_shared_type_field_keeps_its_field_names(self):
        class Order(Aggregate):
            code: Code = field(unique=True)

        ir = build_ir((Order, {"indexes": [Index("code")]}))
        (cluster,) = resolve_shared_types(ir)["clusters"].values()
        assert (
            cluster["aggregate"]["indexes"]
            == (next(iter(ir["clusters"].values()))["aggregate"]["indexes"])
        )
        assert cluster["aggregate"]["fields"]["code"]["max_length"] == 20

    def test_a_process_manager_field_of_a_value_object_type_matches_the_bare_field(
        self,
    ):
        shared = resolve_shared_types(_process_manager_ir(ShipTo))
        bare = _process_manager_ir(Address)
        (shared_pm,) = shared["flows"]["process_managers"].values()
        (bare_pm,) = bare["flows"]["process_managers"].values()
        field_entry = shared_pm["fields"]["ship_to"]
        assert field_entry.pop("shared_type") == fqn(ShipTo)
        assert field_entry == bare_pm["fields"]["ship_to"]

    def test_a_process_manager_field_gets_no_fields_of_a_copy(self):
        class Parcel(Entity):
            weight: int

        type ParcelData = _value_object_from_entity(Parcel)

        ir = _process_manager_ir(ParcelData)
        (manager,) = ir["flows"]["process_managers"].values()
        shared = ir["shared_types"][manager["fields"]["ship_to"]["shared_type"]]
        assert "weight" in shared["fields"]
        (resolved,) = resolve_shared_types(ir)["flows"]["process_managers"].values()
        assert "fields" not in resolved["fields"]["ship_to"]
        assert "target" not in resolved["fields"]["ship_to"]


def _process_manager_ir(annotation) -> dict:
    class Order(Aggregate):
        name: str = field(max_length=5)

    class OrderPlaced(Event):
        order_id: str

    class Shipping(ProcessManager):
        order_id: str
        ship_to: annotation | None = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event: OrderPlaced) -> None:
            self.order_id = event.order_id

    return build_ir(
        Address,
        Order,
        (OrderPlaced, {"part_of": Order}),
        (Shipping, {"stream_categories": ["shop::order"]}),
    )


def _placed_ir(
    id_type, quantity_type, declare_id=field, declare_quantity=field
) -> dict:
    """Return the IR of an ``Order`` and its published ``OrderPlaced``, with these two field types."""

    class Order(Aggregate):
        order_id: str = field(identifier=True, max_length=36)
        customer_id: id_type = declare_id()
        quantity: quantity_type = declare_quantity()

    class OrderPlaced(Event):
        customer_id: id_type = declare_id()
        quantity: quantity_type = declare_quantity()

    return build_ir(Order, (OrderPlaced, {"part_of": Order, "published": True}))


@pytest.fixture
def shared_ir():
    return _placed_ir(CustomerId, Quantity)


@pytest.fixture
def bare_ir():
    return _placed_ir(
        str, int, lambda: field(max_length=36), lambda: field(min_value=1)
    )


def _files(paths: list[Path], root: Path) -> dict[str, str]:
    return {
        path.relative_to(root.resolve()).as_posix(): path.read_text(encoding="utf-8")
        for path in paths
    }


class TestReaders:
    @pytest.mark.parametrize("fmt", ["json", "avro", "protobuf"])
    def test_write_schemas_gives_the_files_of_the_bare_field(
        self, tmp_path, shared_ir, bare_ir, fmt
    ):
        shared = write_schemas(shared_ir, tmp_path / "shared", fmt=fmt)
        bare = write_schemas(bare_ir, tmp_path / "bare", fmt=fmt)
        assert len(shared) == 2
        assert _files(shared, tmp_path / "shared") == _files(bare, tmp_path / "bare")

    def test_write_all_schemas_gives_the_files_of_the_bare_field(
        self, tmp_path, shared_ir, bare_ir
    ):
        shared = write_all_schemas(shared_ir, tmp_path / "shared")
        bare = write_all_schemas(bare_ir, tmp_path / "bare")
        assert len(shared) == 6
        assert _files(shared, tmp_path / "shared") == _files(bare, tmp_path / "bare")

    def test_a_missing_shared_type_leaves_the_written_files(self, tmp_path, shared_ir):
        written = write_schemas(shared_ir, tmp_path)
        broken = {**shared_ir, "shared_types": {}}
        for write in (write_schemas, write_all_schemas):
            with pytest.raises(ValueError, match="CustomerId"):
                write(broken, tmp_path)
        assert all(path.exists() for path in written)

    @pytest.mark.parametrize(
        "generate",
        [
            generate_schemas,
            generate_avro_schemas,
            generate_catalog,
            generate_cluster_diagram,
        ],
    )
    def test_a_generator_gives_the_output_of_the_bare_field(
        self, shared_ir, bare_ir, generate
    ):
        output = generate(shared_ir)
        assert "customer_id" in json.dumps(output)
        assert output == generate(bare_ir)

    def test_the_protobuf_text_matches_the_bare_field(self, shared_ir, bare_ir):
        with pytest.warns(RemovedInProtean021Warning):
            shared = generate_proto_schemas(shared_ir)
        with pytest.warns(RemovedInProtean021Warning):
            bare = generate_proto_schemas(bare_ir)
        assert len(shared) == 2
        assert shared == bare

    def test_the_cluster_diagram_labels_the_field_with_its_base_type(self):
        diagram = generate_cluster_diagram(order_ir(OrderId))
        assert "+value String~required~" in diagram

    def test_the_event_catalog_data_holds_the_type_of_the_shared_type(self, shared_ir):
        (entry,) = build_event_catalog(shared_ir)
        assert entry["fields"]["customer_id"] == {
            "kind": "standard",
            "max_length": 36,
            "min_length": 1,
            "required": True,
            "shared_type": fqn(CustomerId),
            "type": "String",
        }


type Coupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon)
]


class CouponOrder(Aggregate):
    coupon: Coupon


class CouponBundle(Aggregate):
    codes: list[Coupon]


type ConverterOnly = Annotated[CouponCode, field(converter=make_coupon)]
type LayeredCoupon = Annotated[ConverterOnly, field(serializer=dump_coupon_number)]


type NumberedCoupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon_number)
]
type Coupons = list[NumberedCoupon]
type CouponSet = set[NumberedCoupon]
type CouponsByName = dict[str, NumberedCoupon]
type DescribedCoupons = Annotated[Coupons, field(description="Codes in use")]


class CouponCollections(Aggregate):
    codes: Coupons
    distinct: CouponSet
    by_name: CouponsByName
    described: DescribedCoupons


class ConverterOnlyOrder(Aggregate):
    coupon: ConverterOnly = field(serializer=dump_coupon_number)


class LayeredOrder(Aggregate):
    coupon: LayeredCoupon


class TestConvertedSharedType:
    def test_each_entry_holds_the_options_of_its_own_field_call(self):
        ir = build_ir(ConverterOnlyOrder, LayeredOrder)
        inner = ir["shared_types"][fqn(ConverterOnly)]
        assert inner == {
            "name": "ConverterOnly",
            "targets": [],
            "type": "String",
            "converter": "make_coupon",
        }
        layered = ir["shared_types"][fqn(LayeredCoupon)]
        assert layered == {
            "name": "LayeredCoupon",
            "targets": [],
            "type": "Integer",
            "serializer": "dump_coupon_number",
            "shared_type": fqn(ConverterOnly),
        }
        (declared,) = [
            cluster["aggregate"]["fields"]["coupon"]
            for name, cluster in ir["clusters"].items()
            if name.endswith("ConverterOnlyOrder")
        ]
        assert declared == {
            "kind": "standard",
            "required": True,
            "type": "Integer",
            "serializer": "dump_coupon_number",
            "shared_type": fqn(ConverterOnly),
        }
        validate(instance=ir, schema=load_schema())

    def test_a_shared_collection_names_the_stored_type_of_its_items(self):
        ir = build_ir(CouponCollections)
        for alias in (Coupons, CouponSet, CouponsByName):
            assert ir["shared_types"][fqn(alias)]["content_type"] == "Integer", alias
        # It equals the entry of ``Coupons``, which this one names.
        assert "content_type" not in ir["shared_types"][fqn(DescribedCoupons)]
        assert ir["shared_types"][fqn(Coupons)] == {
            "name": "Coupons",
            "targets": [],
            "type": "List",
            "content_type": "Integer",
            "content_shared_type": fqn(NumberedCoupon),
        }
        (cluster,) = ir["clusters"].values()
        for name in ("codes", "distinct", "by_name", "described"):
            assert "content_type" not in cluster["aggregate"]["fields"][name]
        validate(instance=ir, schema=load_schema())

    def test_the_entry_holds_the_type_and_both_names(self):
        ir = build_ir(CouponOrder, CouponBundle)
        entry = ir["shared_types"][fqn(Coupon)]
        assert {
            key: entry[key] for key in ("name", "type", "converter", "serializer")
        } == {
            "name": "Coupon",
            "type": "String",
            "converter": "make_coupon",
            "serializer": "dump_coupon",
        }
        declared = {
            name: described
            for cluster in ir["clusters"].values()
            for name, described in cluster["aggregate"]["fields"].items()
        }
        assert declared["coupon"] == {
            "kind": "standard",
            "required": True,
            "shared_type": fqn(Coupon),
        }
        assert declared["codes"]["content_shared_type"] == fqn(Coupon)
        assert declared["codes"]["content_type"] == "String"
        assert not {"converter", "serializer"} & declared["codes"].keys()
        validate(instance=ir, schema=load_schema())
