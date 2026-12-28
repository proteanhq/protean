import datetime
import enum
import io
import json
import re
import uuid
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from typer.testing import CliRunner

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean._deprecation import RemovedInProtean021Warning
from protean.cli import app
from protean.fields import (
    DateTime,
    Float,
    HasMany,
    Identifier,
    Integer,
    Reference,
    String,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from protean.ir.generators import avro
from protean.ir.generators.avro import (
    generate_avro_schema,
    generate_avro_schemas,
    has_emittable_default,
)
from protean.ir.generators.protobuf import generate_proto_schema, generate_proto_schemas
from protean.ir.generators.schema import generate_schemas
from protean.ir.generators.schema_writer import (
    _relative_schema_path,
    write_all_schemas,
    write_schemas,
)
from protean.utils import fqn


def _f(type_name: str, **extra: Any) -> dict[str, Any]:
    return {"kind": "standard", "type": type_name, **extra}


def _elem(name: str, fields: dict[str, Any], version: int = 1) -> dict[str, Any]:
    return {
        "element_type": "EVENT",
        "name": name,
        "fqn": f"app.{name}",
        "__version__": version,
        "fields": fields,
    }


class TestAvroMapping:
    def test_scalar_and_logical_types(self):
        schema = generate_avro_schema(
            _elem(
                "E",
                {
                    "id": _f("Identifier", identifier=True),
                    "count": _f("Integer", required=True),
                    "ratio": _f("Float", required=True),
                    "flag": _f("Boolean", required=True),
                    "when": _f("DateTime", required=True),
                    "day": _f("Date", required=True),
                },
            )
        )
        assert schema["type"] == "record"
        assert schema["name"] == "E"
        types = {f["name"]: f["type"] for f in schema["fields"]}
        assert types["id"] == "string"
        assert types["count"] == "long"
        assert types["ratio"] == "double"
        assert types["flag"] == "boolean"
        assert types["when"] == "string"
        assert types["day"] == {"type": "int", "logicalType": "date"}

    @pytest.mark.parametrize(
        "extra",
        [{}, {"default": None}, {"default": "<callable>"}],
        ids=["no-default", "none-default", "callable-default"],
    )
    def test_nullable_with_no_static_default_is_null_first_and_defaults_to_null(
        self, extra
    ):
        schema = generate_avro_schema(
            _elem("E", {"note": _f("String", nullable=True, **extra)})
        )
        assert schema["fields"] == [
            {"name": "note", "type": ["null", "string"], "default": None}
        ]

    def test_required_field_has_no_union(self):
        schema = generate_avro_schema(_elem("E", {"name": _f("String", required=True)}))
        name = next(f for f in schema["fields"] if f["name"] == "name")
        assert name["type"] == "string"
        assert "default" not in name

    def test_renamed_from_emits_aliases(self):
        # A declared rename becomes Avro field aliases, so a reader on the new
        # schema resolves data written under the old name.
        schema = generate_avro_schema(
            _elem(
                "E",
                {"new_name": _f("String", required=True, renamed_from=["old_name"])},
            )
        )
        field = next(f for f in schema["fields"] if f["name"] == "new_name")
        assert field["aliases"] == ["old_name"]


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Box(Aggregate):
    name = String()


class Packed(Event, part_of=Box):
    counts: dict[str, int]
    levels: dict[str, Level]
    flags: dict[str, bool]
    ratios: dict[str, float]
    ids: dict[str, uuid.UUID]
    days: dict[str, datetime.date]


class Depot(Aggregate):
    at: datetime.datetime
    ats: list[datetime.datetime]
    by_key: dict[str, datetime.datetime]


class ParcelScanned(Event, part_of=Depot):
    at: datetime.datetime
    ats: list[datetime.datetime]
    by_key: dict[str, datetime.datetime]


class ScanParcel(Command, part_of=Depot):
    at: datetime.datetime
    ats: list[datetime.datetime]
    by_key: dict[str, datetime.datetime]


class ScanWindow(ValueObject, part_of=Depot):
    at: datetime.datetime
    ats: list[datetime.datetime]
    by_key: dict[str, datetime.datetime]


class ParcelDelivered(Event, part_of=Depot):
    at: datetime.datetime | None = None


class TestAvroRoundTrip:
    def test_generated_schema_parses_with_fastavro(self):
        fastavro = pytest.importorskip("fastavro")
        schema = generate_avro_schema(
            _elem(
                "OrderPlaced",
                {
                    "order_id": _f("Identifier", identifier=True),
                    "qty": _f("Integer", required=True),
                    "note": _f("String"),
                    "when": _f("DateTime"),
                },
            )
        )
        # parse_schema raises on an invalid schema.
        parsed = fastavro.parse_schema(schema)
        assert parsed["name"].endswith("OrderPlaced")

    def test_event_with_dicts_of_scalars_round_trips(self, test_domain):
        fastavro = pytest.importorskip("fastavro")
        test_domain.register(Box)
        test_domain.register(Packed)
        test_domain.init(traverse=False)
        item_id = uuid.uuid4()
        day = datetime.date(2026, 1, 2)
        payload = Packed(
            counts={"a": 1},
            levels={"a": Level.HIGH},
            flags={"a": True},
            ratios={"a": 1.5},
            ids={"a": item_id},
            days={"a": day},
        ).to_dict()

        schemas = generate_avro_schemas(test_domain.to_ir())
        schema = fastavro.parse_schema(schemas[fqn(Packed)])
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, schema, payload)
        buffer.seek(0)

        assert fastavro.schemaless_reader(buffer, schema) == {
            "counts": {"a": 1},
            "levels": {"a": 2},
            "flags": {"a": True},
            "ratios": {"a": 1.5},
            "ids": {"a": item_id},
            "days": {"a": day},
        }

    @pytest.mark.parametrize("cls", [ParcelScanned, ScanParcel, Depot, ScanWindow])
    def test_datetimes_round_trip_as_the_strings_of_to_dict(self, test_domain, cls):
        """The Avro schema encodes the `to_dict()` payload of a datetime (#2987)."""
        fastavro = pytest.importorskip("fastavro")
        test_domain.register(Depot)
        test_domain.register(cls)
        test_domain.init(traverse=False)
        moment = datetime.datetime(2024, 1, 2, 3, 4, 5, 123456)
        payload = cls(at=moment, ats=[moment], by_key={"a": moment}).to_dict()
        payload.pop("_metadata", None)

        schema = generate_avro_schemas(test_domain.to_ir())[fqn(cls)]
        types = {f["name"]: f["type"] for f in schema["fields"]}
        assert types["at"] == "string"
        assert types["ats"] == {"type": "array", "items": "string"}
        assert types["by_key"] == {"type": "map", "values": "string"}

        parsed = fastavro.parse_schema(schema)
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, parsed, payload)
        buffer.seek(0)

        # An aggregate's payload holds ``_version``, which its schema leaves out.
        payload.pop("_version", None)
        assert "05.123456" in payload["at"]
        assert fastavro.schemaless_reader(buffer, parsed) == payload

    @pytest.mark.parametrize(
        "moment", [datetime.datetime(2024, 1, 2, 3, 4, 5, 123456), None]
    )
    def test_an_optional_datetime_round_trips(self, test_domain, moment):
        fastavro = pytest.importorskip("fastavro")
        test_domain.register(Depot)
        test_domain.register(ParcelDelivered)
        test_domain.init(traverse=False)
        payload = ParcelDelivered(at=moment).to_dict()
        payload.pop("_metadata")
        assert (payload["at"] is None) is (moment is None)

        schema = generate_avro_schemas(test_domain.to_ir())[fqn(ParcelDelivered)]
        [field] = schema["fields"]
        assert field["type"] == ["null", "string"]

        parsed = fastavro.parse_schema(schema)
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, parsed, payload)
        buffer.seek(0)
        assert fastavro.schemaless_reader(buffer, parsed) == payload

    @pytest.mark.parametrize(
        ("default", "text"),
        [
            (1700000000, "2023-11-14T22:13:20+00:00"),
            ("2020-01-01", "2020-01-01T00:00:00+00:00"),
            (datetime.datetime(2020, 1, 1), "2020-01-01T00:00:00+00:00"),
            (
                datetime.datetime(
                    2020, 1, 1, tzinfo=datetime.timezone(datetime.timedelta(hours=5))
                ),
                "2019-12-31T19:00:00+00:00",
            ),
        ],
    )
    def test_a_datetime_identifier_default_is_the_string_of_to_dict(
        self, test_domain, default, text
    ):
        fastavro = pytest.importorskip("fastavro")

        class Reading(Aggregate):
            taken_at = DateTime(identifier=True, default=default)

        test_domain.register(Reading)
        test_domain.init(traverse=False)

        schema = generate_avro_schemas(test_domain.to_ir())[fqn(Reading)]

        assert schema["fields"] == [
            {"name": "taken_at", "type": "string", "default": text}
        ]
        assert Reading().to_dict()["taken_at"] == text
        fastavro.parse_schema(schema)

    @pytest.mark.parametrize(
        "default", ["soon", True, 10**30, None, "0001-01-01T00:00:00+05:00"]
    )
    def test_a_default_that_does_not_convert_to_a_utc_datetime_is_left_out(
        self, default
    ):
        field = _f("DateTime", required=True, default=default)

        schema = generate_avro_schema(_elem("E", {"at": field}))

        assert schema["fields"] == [{"name": "at", "type": "string"}]
        assert has_emittable_default(field) is False


class TestProtobufMapping:
    def test_types_labels_and_field_numbers(self):
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(
                _elem(
                    "E",
                    {
                        "aaa": _f("String", required=True),
                        "bbb": _f("Integer", nullable=True),
                        "ccc": _f("DateTime", nullable=True),
                    },
                )
            )
        assert 'syntax = "proto3";' in proto
        assert 'import "google/protobuf/timestamp.proto";' in proto
        # Field numbers run from 1 in sorted field-name order.
        assert "  string aaa = 1;" in proto
        assert "  optional int64 bbb = 2;" in proto
        assert "  optional .google.protobuf.Timestamp ccc = 3;" in proto

    def test_repeated_for_list(self):
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(
                _elem("E", {"tags": {"kind": "standard", "type": "List"}})
            )
        assert "  repeated string tags = 1;" in proto

    def test_field_numbers_follow_sorted_name_order(self):
        element = _elem(
            "E", {"z": _f("String", nullable=True), "a": _f("Integer", required=True)}
        )
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(element)
        assert "  int64 a = 1;" in proto
        assert "  optional string z = 2;" in proto

    def test_regenerating_an_unchanged_schema_is_byte_identical(self):
        element = _elem("E", {"z": _f("String"), "a": _f("Integer", required=True)})
        with pytest.warns(RemovedInProtean021Warning):
            assert generate_proto_schema(element) == generate_proto_schema(element)

    def test_adding_a_field_renumbers_alphabetically_later_fields(self):
        # The generator assigns field numbers at emission, in sorted field-name
        # order. It stores no numbers, so they change as the schema evolves.
        # docs/reference/cli/schema.md states this caveat. Inserting 'a' shifts
        # the number of every field after it in alphabetical order.
        with pytest.warns(RemovedInProtean021Warning):
            before = generate_proto_schema(
                _elem("E", {"b": _f("String"), "c": _f("String")})
            )
        with pytest.warns(RemovedInProtean021Warning):
            after = generate_proto_schema(
                _elem("E", {"a": _f("String"), "b": _f("String"), "c": _f("String")})
            )
        assert "  string b = 1;" in before
        assert "  string a = 1;" in after
        assert "  string b = 2;" in after


class OrderWithOrderId(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlacedWithQuantity(Event, part_of=OrderWithOrderId):
    __version__ = 2
    order_id = Identifier(identifier=True)
    qty = Integer(required=True)


class TestSchemaWriterFormats:
    def _ir(self, test_domain):
        test_domain.register(OrderWithOrderId)
        test_domain.register(OrderPlacedWithQuantity)
        test_domain.init(traverse=False)
        return test_domain.to_ir()

    @pytest.mark.parametrize("fmt,ext", [("avro", "avsc"), ("protobuf", "proto")])
    def test_per_version_files_written(self, test_domain, tmp_path, fmt, ext):
        ir = self._ir(test_domain)
        written = write_schemas(ir, tmp_path, fmt=fmt)
        assert len(written) > 0
        assert any(
            str(p).endswith(f"OrderPlacedWithQuantity.v2.{ext}") for p in written
        )

    def test_unknown_format_raises(self, tmp_path):
        with pytest.raises(ValueError, match="Unknown schema format"):
            write_schemas({}, tmp_path, fmt="yaml")

    def test_non_data_and_fieldless_elements_are_skipped(self, tmp_path):
        # The aggregate has no fields. The cluster has no data events.
        ir = {
            "clusters": {
                "app.Empty": {
                    "aggregate": {
                        "element_type": "AGGREGATE",
                        "name": "Empty",
                        "fqn": "app.Empty",
                    }
                }
            },
            "projections": {},
        }
        assert write_schemas(ir, tmp_path, fmt="avro") == []


class TestAvroComplexFields:
    @staticmethod
    def _money():
        return {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _f("Float", required=True)},
        }

    def test_nested_value_object_and_dedup(self):
        order = _elem(
            "Order",
            {
                "total": _vo_field("app.Money"),
                "fee": _vo_field("app.Money", kind="has_one"),
            },
        )
        schema = generate_avro_schema(
            order, all_elements={"app.Money": self._money(), "app.Order": order}
        )
        total = next(f for f in schema["fields"] if f["name"] == "total")
        fee = next(f for f in schema["fields"] if f["name"] == "fee")
        # Fields come out sorted, so `fee` comes first and defines the Money
        # record. `total` comes second and refers to the record by full name
        # (namespace.Name).
        assert fee["type"][1]["type"] == "record"
        assert fee["type"][1]["name"] == "Money"
        assert total["type"] == ["null", "app.Money"]

    def test_cross_namespace_value_object_referenced_twice_is_valid(self):
        # A shared-kernel value object reused across clusters must be referenced
        # by full name. A bare short name would resolve against the enclosing
        # namespace and name a type that does not exist.
        fastavro = pytest.importorskip("fastavro")
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "shared.kernel.Money",
            "fields": {"amount": _f("Float", required=True)},
        }
        order = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "sales.ordering.Order",
            "fields": {
                "total": _vo_field("shared.kernel.Money"),
                "fee": _vo_field("shared.kernel.Money"),
            },
        }
        schema = generate_avro_schema(
            order,
            all_elements={
                "shared.kernel.Money": money,
                "sales.ordering.Order": order,
            },
        )
        # parse_schema raises if the second reference is invalid.
        fastavro.parse_schema(schema)
        total = next(f for f in schema["fields"] if f["name"] == "total")
        fee = next(f for f in schema["fields"] if f["name"] == "fee")
        assert fee["type"][1]["namespace"] == "shared.kernel"
        assert total["type"] == ["null", "shared.kernel.Money"]

    def test_has_many_and_value_object_list_become_array_of_record(self):
        order = _elem(
            "Order",
            {
                "items": {
                    "kind": "has_many",
                    "type": "List",
                    "target": "app.Money",
                    "required": True,
                }
            },
        )
        schema = generate_avro_schema(
            order, all_elements={"app.Money": self._money(), "app.Order": order}
        )
        items = next(f for f in schema["fields"] if f["name"] == "items")
        assert items["type"]["type"] == "array"
        assert items["type"]["items"]["type"] == "record"

    def test_dict_becomes_map_and_reference_becomes_string(self):
        schema = generate_avro_schema(
            _elem(
                "E",
                {
                    "meta": {"kind": "standard", "type": "Dict", "required": True},
                    "owner": {"kind": "reference", "type": "Reference"},
                },
            )
        )
        types = {f["name"]: f["type"] for f in schema["fields"]}
        assert types["meta"] == {"type": "map", "values": "string"}
        assert types["owner"] == ["null", "string"]

    @pytest.mark.parametrize(
        ("container", "avro_container", "item_key"),
        [
            ("List", "array", "items"),
            ("Set", "array", "items"),
            ("Dict", "map", "values"),
        ],
    )
    @pytest.mark.parametrize(
        ("content_type", "avro_type"),
        [
            (None, "string"),
            ("Any", "string"),
            ("String", "string"),
            ("Identifier", "string"),
            ("Auto", "string"),
            ("Bytes", "string"),
            ("Decimal", "string"),
            ("Duration", "string"),
            ("Time", "string"),
            ("Integer", "long"),
            ("Float", "double"),
            ("Boolean", "boolean"),
            ("UUID", {"type": "string", "logicalType": "uuid"}),
            ("Date", {"type": "int", "logicalType": "date"}),
            ("DateTime", "string"),
        ],
    )
    def test_collection_items_take_the_avro_type_of_the_content_type(
        self, container, avro_container, item_key, content_type, avro_type
    ):
        field = _f(container, required=True)
        if content_type is not None:
            field["content_type"] = content_type
        schema = generate_avro_schema(_elem("E", {"entries": field}))
        [entries] = schema["fields"]
        assert entries["type"] == {"type": avro_container, item_key: avro_type}

    def test_unresolvable_target_falls_back_to_map(self):
        schema = generate_avro_schema(_elem("E", {"x": _vo_field("")}))
        x = next(f for f in schema["fields"] if f["name"] == "x")
        assert x["type"] == ["null", {"type": "map", "values": "string"}]


class OrderPlaced(Event, part_of=OrderWithOrderId):
    order_id = Identifier(identifier=True)


class Customer(Aggregate):
    email = String()


class CustomerLookup(Projection):
    email = Identifier(identifier=True, required=True)
    customer_id = Identifier()


class Ref(ValueObject):
    ref_id = Identifier()


class Account(Aggregate):
    ref = ValueObjectField(Ref)


class AccountOpened(Event, part_of=Account):
    customer_id = Identifier(required=True)


class TestGenerateAllSchemas:
    def test_avro_and_proto_cover_all_data_elements(self, test_domain):

        test_domain.register(OrderWithOrderId)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()

        avro = generate_avro_schemas(ir)
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schemas(ir)
        assert any("OrderPlaced" in k for k in avro)
        assert any("OrderPlaced" in k for k in proto)

    def test_identifier_fields_are_plain_strings_without_uuid(self, test_domain):

        test_domain.register(Customer)
        test_domain.register(CustomerLookup)
        test_domain.init(traverse=False)

        avro = generate_avro_schemas(test_domain.to_ir())
        lookup = next((s for k, s in avro.items() if "CustomerLookup" in k), None)
        assert lookup is not None
        fields = {f["name"]: f for f in lookup["fields"]}
        assert fields["email"]["type"] == "string"
        assert fields["customer_id"]["type"] == ["null", "string"]
        assert fields["customer_id"]["default"] is None

        assert _uuid_logical_types(avro) == []

    def test_required_and_nested_identifiers_are_plain_strings(self, test_domain):

        test_domain.register(Ref)
        test_domain.register(Account)
        test_domain.register(AccountOpened)
        test_domain.init(traverse=False)

        avro = generate_avro_schemas(test_domain.to_ir())

        opened = next((s for k, s in avro.items() if "AccountOpened" in k), None)
        assert opened is not None
        opened_fields = {f["name"]: f for f in opened["fields"]}
        assert opened_fields["customer_id"]["type"] == "string"

        account = next((s for k, s in avro.items() if k.endswith(".Account")), None)
        assert account is not None
        ref = next(f for f in account["fields"] if f["name"] == "ref")
        assert ref["type"][0] == "null"
        ref_record = ref["type"][1]
        assert ref_record["type"] == "record"
        nested = {f["name"]: f["type"] for f in ref_record["fields"]}
        assert nested["ref_id"] == ["null", "string"]

        assert _uuid_logical_types(avro) == []


def _uuid_logical_types(schemas: dict[str, Any]) -> list[Any]:
    found: list[Any] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("logicalType") == "uuid":
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    assert schemas
    walk(list(schemas.values()))
    return found


class TestSchemaGenerateCLI:
    def test_generate_avro_via_cli(self, test_domain, tmp_path):

        test_domain.register(OrderWithOrderId)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)

        ir_file = tmp_path / "ir.json"
        ir_file.write_text(json.dumps(test_domain.to_ir()), encoding="utf-8")
        out = tmp_path / "out"

        result = CliRunner().invoke(
            app,
            [
                "schema",
                "generate",
                "--ir",
                str(ir_file),
                "--output",
                str(out),
                "-f",
                "avro",
            ],
        )
        assert result.exit_code == 0
        assert list((out / "schemas").rglob("*.avsc"))

    def test_unknown_format_aborts(self, tmp_path):
        ir_file = tmp_path / "ir.json"
        ir_file.write_text(
            json.dumps({"clusters": {}, "projections": {}}), encoding="utf-8"
        )

        result = CliRunner().invoke(
            app, ["schema", "generate", "--ir", str(ir_file), "-f", "yaml"]
        )
        assert result.exit_code != 0


class TestAvroFieldMetadata:
    def test_auto_default_and_docs(self):
        schema = generate_avro_schema(
            {
                "element_type": "EVENT",
                "name": "E",
                "fqn": "app.E",
                "description": "An event",
                "fields": {
                    "seq": {
                        "kind": "auto",
                        "type": "Auto",
                        "required": True,
                    },
                    "status": _f("String", required=True, default="new"),
                    "note": _f("String", description="a note"),
                },
            }
        )
        assert schema["doc"] == "An event"
        by_name = {f["name"]: f for f in schema["fields"]}
        assert by_name["seq"]["type"] == "string"
        assert by_name["status"]["default"] == "new"
        assert by_name["note"]["doc"] == "a note"


class TestFlatElementSkips:
    def _ir(self):
        return {
            "clusters": {
                "app.C": {
                    "aggregate": {
                        "element_type": "AGGREGATE",
                        "name": "C",
                        "fqn": "app.C",
                        "fields": {"id": _f("Identifier", identifier=True)},
                    },
                    "events": {
                        # A data type with no "fields" key.
                        "app.NoFields": {
                            "element_type": "EVENT",
                            "name": "NoFields",
                            "fqn": "app.NoFields",
                        },
                        # A non-data element type.
                        "app.NotData": {
                            "element_type": "SUBSCRIBER",
                            "name": "NotData",
                            "fqn": "app.NotData",
                            "fields": {"x": _f("String")},
                        },
                    },
                }
            },
            "projections": {},
        }

    def test_avro_generator_skips_fieldless_and_non_data_elements(self):
        self._assert_skips(generate_avro_schemas(self._ir()))

    def test_protobuf_generator_skips_fieldless_and_non_data_elements(self):
        with pytest.warns(RemovedInProtean021Warning):
            schemas = generate_proto_schemas(self._ir())
        self._assert_skips(schemas)

    @staticmethod
    def _assert_skips(schemas: dict[str, Any]) -> None:
        assert "app.C" in schemas
        assert "app.NoFields" not in schemas
        assert "app.NotData" not in schemas

    def test_write_schemas_skips(self, tmp_path):
        written = write_schemas(self._ir(), tmp_path, fmt="avro")
        names = [p.name for p in written]
        assert names == ["C.v1.avsc"]


class TestProtobufComplexFields:
    def test_auto_reference_and_dict(self):
        # The sorted field order is meta, ref, seq, so the numbers are 1, 2, 3.
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(
                _elem(
                    "E",
                    {
                        "seq": {
                            "kind": "auto",
                            "type": "Auto",
                            "required": True,
                        },
                        "ref": {"kind": "reference", "type": "Ref"},
                        "meta": {"kind": "standard", "type": "Dict"},
                    },
                )
            )
        # A map takes no label. A reference and an auto field map to string.
        assert "  map<string, string> meta = 1;" in proto
        assert "  optional string ref = 2;" in proto
        assert "  string seq = 3;" in proto

    def test_unresolvable_value_object_target_becomes_map(self):
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(
                _elem("E", {"x": {"kind": "value_object", "type": "VO", "target": ""}})
            )
        assert "  map<string, string> x = 1;" in proto

    def test_without_import_path_referenced_messages_are_inlined(self):
        # With no import_path, the file defines Money and Currency itself, as
        # sibling messages named by their short names.
        currency = {
            "element_type": "VALUE_OBJECT",
            "name": "Currency",
            "fqn": "app.Currency",
            "fields": {
                "code": _f("String", required=True),
                "at": _f("DateTime", nullable=True),
            },
        }
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {
                "amount": _f("Float", required=True),
                "currency": _vo_field("app.Currency"),
            },
        }
        # Order reaches Currency directly and through Money, so the generator
        # must skip a message it already wrote.
        order = _elem(
            "Order",
            {
                "total": _vo_field("app.Money"),
                "fees": {"kind": "has_many", "type": "VO", "target": "app.Money"},
                "cur": _vo_field("app.Currency"),
            },
        )
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schema(
                order,
                all_elements={
                    "app.Money": money,
                    "app.Currency": currency,
                    "app.Order": order,
                },
            )
        assert proto == (
            'syntax = "proto3";\n'
            "package app;\n"
            'import "google/protobuf/timestamp.proto";\n'
            "\n"
            "message Order {\n"
            "  optional Currency cur = 1;\n"
            "  repeated Money fees = 2;\n"
            "  optional Money total = 3;\n"
            "}\n"
            "\n"
            "message Currency {\n"
            "  optional .google.protobuf.Timestamp at = 1;\n"
            "  string code = 2;\n"
            "}\n"
            "\n"
            "message Money {\n"
            "  double amount = 1;\n"
            "  optional Currency currency = 2;\n"
            "}\n"
        )


_PROTO_SCALARS = {
    "string",
    "bytes",
    "bool",
    "int32",
    "int64",
    "uint32",
    "uint64",
    "sint32",
    "sint64",
    "fixed32",
    "fixed64",
    "sfixed32",
    "sfixed64",
    "float",
    "double",
}
_TIMESTAMP_IMPORT = "google/protobuf/timestamp.proto"
_IMPORT_RE = re.compile(r'^import "([^"]+)";$', re.MULTILINE)
_HEADER_LINE_RE = re.compile(
    r'^(?:syntax = "proto3";|package (?P<package>[\w.]+);|import "(?P<import>[^"]+)";)$'
)
_MESSAGE_OPEN_RE = re.compile(r"^(?P<indent>(?:  )*)message (?P<name>\w+) \{$")
_FIELD_RE = re.compile(
    r"^(?P<indent>(?:  )+)(?:optional |repeated )?"
    r"(?P<type>map<string, [.\w]+>|[.\w]+) \w+ = \d+;$"
)


def _parse_proto(text: str) -> dict[str, Any]:
    """Parse the generator's output shape, and fail the test on any other line.

    Returns:
        ``messages`` holds scoped names such as ``Outer.Inner``. ``types`` pairs
        each field type with its scope.
    """
    packages: list[str] = []
    imports: list[str] = []
    messages: list[str] = []
    types: list[tuple[str, str]] = []
    scope: list[str] = []
    for line in text.splitlines():
        if not line:
            continue
        if not scope and (header := _HEADER_LINE_RE.match(line)):
            if header["package"]:
                packages.append(header["package"])
            if header["import"]:
                imports.append(header["import"])
            continue
        _parse_message_line(line, scope, messages, types)
    assert scope == [], "unclosed message block"
    assert len(packages) == 1, packages
    assert len(imports) == len(set(imports)), f"duplicate import in {imports}"
    return {
        "package": packages[0],
        "imports": imports,
        "messages": messages,
        "types": types,
    }


def _parse_message_line(
    line: str, scope: list[str], messages: list[str], types: list[tuple[str, str]]
) -> None:
    """Read a message opening, a closing brace or a field into the parse state.

    ``scope`` holds the enclosing message names and changes as blocks open and
    close. Any other line fails the test.
    """
    if opened := _MESSAGE_OPEN_RE.match(line):
        assert len(opened["indent"]) == 2 * len(scope), line
        scope.append(opened["name"])
        messages.append(".".join(scope))
        return
    if line == "  " * (len(scope) - 1) + "}" and scope:
        scope.pop()
        return
    field = _FIELD_RE.match(line)
    assert field is not None and scope, f"unexpected line: {line!r}"
    assert len(field["indent"]) == 2 * len(scope), line
    types.append((".".join(scope), field["type"]))


def _assert_valid_proto_tree(schemas_dir: Path) -> dict[str, dict[str, Any]]:
    """Check the generator's ``.proto`` output shape across a written tree.

    Every ``<package>.<message>`` is defined once across the tree, every import
    names a file in the tree, and every non-scalar field type resolves to a
    message the file defines or imports. A bare name is looked up from the
    innermost enclosing message outwards, as ``protoc`` does. Returns the
    parsed files by path.
    """
    files = {
        p.relative_to(schemas_dir).as_posix(): _parse_proto(p.read_text())
        for p in sorted(schemas_dir.rglob("*.proto"))
    }
    assert files, "the tree holds no .proto files"

    _assert_each_message_defined_once(files)
    for path, parsed in files.items():
        own = {f"{parsed['package']}.{m}" for m in parsed["messages"]}
        visible = own | _imported_messages(path, parsed, files)
        for scope, proto_type in parsed["types"]:
            _assert_type_resolves(path, parsed, scope, proto_type, own, visible)
    return files


def _assert_each_message_defined_once(files: dict[str, dict[str, Any]]) -> None:
    defined_in: dict[str, list[str]] = {}
    for path, parsed in files.items():
        for message in parsed["messages"]:
            defined_in.setdefault(f"{parsed['package']}.{message}", []).append(path)
    duplicates = {name: paths for name, paths in defined_in.items() if len(paths) > 1}
    assert duplicates == {}


def _imported_messages(
    path: str, parsed: dict[str, Any], files: dict[str, dict[str, Any]]
) -> set[str]:
    """Return the full names of the messages in the files ``parsed`` imports.

    Skips the Timestamp import and asserts that every other imported file is
    in ``files``.
    """
    imported_messages: set[str] = set()
    for imported in parsed["imports"]:
        if imported == _TIMESTAMP_IMPORT:
            continue
        assert imported in files, f"{path} imports missing {imported}"
        target = files[imported]
        imported_messages |= {f"{target['package']}.{m}" for m in target["messages"]}
    return imported_messages


def _assert_type_resolves(
    path: str,
    parsed: dict[str, Any],
    scope: str,
    proto_type: str,
    own: set[str],
    visible: set[str],
) -> None:
    """Check that a field or map value type is a scalar or a visible message."""
    proto_type = proto_type.removeprefix("map<string, ").removesuffix(">")
    if proto_type in _PROTO_SCALARS:
        return
    if proto_type == ".google.protobuf.Timestamp":
        assert _TIMESTAMP_IMPORT in parsed["imports"]
        return
    if proto_type.startswith("."):
        assert proto_type[1:] in visible, f"{path}: {proto_type} unresolved"
        return
    # A bare name names a message in this file, searched from the
    # innermost scope outwards.
    parts = scope.split(".")
    candidates = [
        ".".join([parsed["package"], *parts[:depth], proto_type])
        for depth in range(len(parts), -1, -1)
    ]
    assert any(c in own for c in candidates), f"{path}: {proto_type}"


def _vo_field(target: str, kind: str = "value_object") -> dict[str, Any]:
    return {"kind": kind, "type": "VO", "target": target, "nullable": True}


# The class is at module level, so its fqn and proto package are a plain dotted
# module path. A class defined in a function carries "<locals>" in its fqn.
class Dimensions(ValueObject, part_of="Order"):
    weight = Float()


class Package(Entity, part_of="Order"):
    dimensions = ValueObjectField(Dimensions)


class Order(Aggregate):
    name = String()
    packages = HasMany(Package)


class ShippingAddress(ValueObject):
    city = String()


class CustomerCard(Projection):
    customer_id = Identifier(identifier=True)
    address = ValueObjectField(ShippingAddress)


class CustomerReport(Projection):
    customer_id = Identifier(identifier=True)
    address = ValueObjectField(ShippingAddress)


class TestProtobufSchemaTree:
    def _repro_ir(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Package)
        test_domain.register(Dimensions)
        test_domain.init(traverse=False)
        return test_domain.to_ir()

    def test_repro_tree_defines_each_message_once_and_imports_it(
        self, test_domain, tmp_path
    ):
        write_schemas(self._repro_ir(test_domain), tmp_path, fmt="protobuf")
        files = _assert_valid_proto_tree(tmp_path / "schemas")

        dims_path = "Order/value_objects/Dimensions.v1.proto"
        package_path = "Order/entities/Package.v1.proto"
        order_path = "Order/aggregates/Order.v1.proto"
        assert [p for p, f in files.items() if "Dimensions" in f["messages"]] == [
            dims_path
        ]
        assert [p for p, f in files.items() if "Package" in f["messages"]] == [
            package_path
        ]

        order_text = (tmp_path / "schemas" / order_path).read_text()
        package_pkg = files[package_path]["package"]
        assert f'import "{package_path}";' in order_text
        assert f"  repeated .{package_pkg}.Package packages = " in order_text

        package_text = (tmp_path / "schemas" / package_path).read_text()
        dims_pkg = files[dims_path]["package"]
        assert f'import "{dims_path}";' in package_text
        assert f"  optional .{dims_pkg}.Dimensions dimensions = " in package_text

    def test_rewriting_the_tree_is_byte_identical(self, test_domain, tmp_path):
        ir = self._repro_ir(test_domain)
        first = {
            p.relative_to(tmp_path / "a"): p.read_bytes()
            for p in write_schemas(ir, tmp_path / "a", fmt="protobuf")
        }
        second = {
            p.relative_to(tmp_path / "b"): p.read_bytes()
            for p in write_schemas(ir, tmp_path / "b", fmt="protobuf")
        }
        assert first
        assert first == second

    def test_write_all_schemas_writes_the_importing_tree(self, test_domain, tmp_path):
        write_all_schemas(self._repro_ir(test_domain), tmp_path)
        _assert_valid_proto_tree(tmp_path / "schemas")
        order = (tmp_path / "schemas/Order/aggregates/Order.v1.proto").read_text()
        assert 'import "Order/entities/Package.v1.proto";' in order
        assert "message Package {" not in order

    @staticmethod
    def _cross_module_ir() -> dict[str, Any]:
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "shared.kernel.Money",
            "fields": {
                "amount": _f("Float", required=True),
                "at": _f("DateTime"),
            },
        }
        order = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "sales.ordering.Order",
            "fields": {
                "id": _f("Identifier", identifier=True),
                "total": _vo_field("shared.kernel.Money"),
                "fee": _vo_field("shared.kernel.Money"),
                "placed_at": _f("DateTime"),
            },
        }
        return {
            "clusters": {
                "shared.kernel.Wallet": {
                    "aggregate": {
                        "element_type": "AGGREGATE",
                        "name": "Wallet",
                        "fqn": "shared.kernel.Wallet",
                        "fields": {"id": _f("Identifier", identifier=True)},
                    },
                    "value_objects": {"shared.kernel.Money": money},
                },
                "sales.ordering.Order": {"aggregate": order},
            },
            "projections": {},
        }

    def test_cross_module_value_object_keeps_its_own_full_name(self, tmp_path):
        write_schemas(self._cross_module_ir(), tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")

        order = (tmp_path / "schemas/Order/aggregates/Order.v1.proto").read_text()
        money_import = 'import "Wallet/value_objects/Money.v1.proto";'
        assert order.count(money_import) == 1
        assert "  optional .shared.kernel.Money fee = " in order
        assert "  optional .shared.kernel.Money total = " in order
        assert "message Money {" not in order
        # Imports are one sorted list, the timestamp import included.
        imports = _IMPORT_RE.findall(order)
        assert imports == sorted(imports)
        assert imports == [
            "Wallet/value_objects/Money.v1.proto",
            _TIMESTAMP_IMPORT,
        ]

    def test_repeating_package_parts_use_root_relative_names(self, tmp_path):
        # In package f.f.f, protoc would read a bare "f.f.f.V" as "f.f.f.f.f.V",
        # so a cross-file type must carry the leading dot.
        vo = {
            "element_type": "VALUE_OBJECT",
            "name": "V",
            "fqn": "f.f.f.V",
            "fields": {"x": _f("String")},
        }
        agg = {
            "element_type": "AGGREGATE",
            "name": "A",
            "fqn": "f.f.f.A",
            "fields": {"v": _vo_field("f.f.f.V")},
        }
        ir = {
            "clusters": {
                "f.f.f.A": {"aggregate": agg, "value_objects": {"f.f.f.V": vo}}
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/A/aggregates/A.v1.proto").read_text()
        assert "  optional .f.f.f.V v = 1;" in text

    def test_reference_field_is_string_and_adds_no_import(self, tmp_path):
        agg = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "app.Order",
            "fields": {
                "id": _f("Identifier", identifier=True),
                "items": _vo_field("app.Item", kind="has_many"),
            },
        }
        item = {
            "element_type": "ENTITY",
            "name": "Item",
            "fqn": "app.Item",
            "fields": {"order": {"kind": "reference", "type": "Ref", "to": "Order"}},
        }
        ir = {
            "clusters": {
                "app.Order": {"aggregate": agg, "entities": {"app.Item": item}}
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/Order/entities/Item.v1.proto").read_text()
        assert "  optional string order = 1;" in text
        assert "import " not in text

    def test_self_reference_imports_nothing(self, tmp_path):
        node = {
            "element_type": "VALUE_OBJECT",
            "name": "Node",
            "fqn": "app.Node",
            "fields": {"child": _vo_field("app.Node")},
        }
        agg = {
            "element_type": "AGGREGATE",
            "name": "Tree",
            "fqn": "app.Tree",
            "fields": {"id": _f("Identifier", identifier=True)},
        }
        ir = {
            "clusters": {
                "app.Tree": {"aggregate": agg, "value_objects": {"app.Node": node}}
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/Tree/value_objects/Node.v1.proto").read_text()
        assert "  optional Node child = 1;" in text
        assert "import " not in text

    def test_projection_imports_value_object_from_its_cluster(self, tmp_path):
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _f("Float")},
        }
        agg = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "app.Order",
            "fields": {"id": _f("Identifier", identifier=True)},
        }
        dashboard = {
            "element_type": "PROJECTION",
            "name": "Dashboard",
            "fqn": "app.Dashboard",
            "fields": {"total": _vo_field("app.Money")},
        }
        ir = {
            "clusters": {
                "app.Order": {"aggregate": agg, "value_objects": {"app.Money": money}}
            },
            "projections": {"app.Dashboard": {"projection": dashboard}},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/projections/Dashboard.v1.proto").read_text()
        assert 'import "Order/value_objects/Money.v1.proto";' in text
        assert "  optional .app.Money total = 1;" in text

    def test_target_without_a_file_is_inlined_without_an_import(self):
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _f("Float")},
        }
        currency = {
            "element_type": "VALUE_OBJECT",
            "name": "Currency",
            "fqn": "app.Currency",
            "fields": {"code": _f("String")},
        }
        order = _elem(
            "Order",
            {"total": _vo_field("app.Money"), "cur": _vo_field("app.Currency")},
        )
        paths = {"app.Currency": "Order/value_objects/Currency.v1.proto"}
        proto = generate_proto_schema(
            order,
            all_elements={"app.Money": money, "app.Currency": currency},
            import_path=paths.get,
        )
        # Currency has a file, so it is imported; Money has none, so it is
        # defined as a nested message inside Order.
        assert proto == (
            'syntax = "proto3";\n'
            "package app;\n"
            'import "Order/value_objects/Currency.v1.proto";\n'
            "\n"
            "message Order {\n"
            "  optional .app.Currency cur = 1;\n"
            "  optional Money total = 2;\n"
            "\n"
            "  message Money {\n"
            "    double amount = 1;\n"
            "  }\n"
            "}\n"
        )

    def test_nested_target_imports_the_files_its_own_fields_use(self):
        # Money has no file but refers to Currency, which has one: the file
        # that nests Money imports Currency on its behalf.
        currency = {
            "element_type": "VALUE_OBJECT",
            "name": "Currency",
            "fqn": "app.Currency",
            "fields": {"code": _f("String")},
        }
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"currency": _vo_field("app.Currency")},
        }
        order = _elem("Order", {"total": _vo_field("app.Money")})
        paths = {"app.Currency": "Order/value_objects/Currency.v1.proto"}
        proto = generate_proto_schema(
            order,
            all_elements={"app.Money": money, "app.Currency": currency},
            import_path=paths.get,
        )
        assert _IMPORT_RE.findall(proto) == ["Order/value_objects/Currency.v1.proto"]
        assert "    optional .app.Currency currency = 1;" in proto
        assert "  message Money {" in proto

    def test_empty_import_path_counts_as_no_file(self):
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _f("Float")},
        }
        order = _elem("Order", {"total": _vo_field("app.Money")})
        proto = generate_proto_schema(
            order, all_elements={"app.Money": money}, import_path=lambda _: ""
        )
        assert "import " not in proto
        assert "  optional Money total = 1;" in proto
        assert "  message Money {" in proto

    def test_element_without_fqn_does_not_import_itself(self):
        node = {
            "element_type": "VALUE_OBJECT",
            "name": "Node",
            "fields": {"child": _vo_field("app.Node")},
        }
        proto = generate_proto_schema(
            node, import_path={"app.Node": "T/value_objects/Node.v1.proto"}.get
        )
        assert "import " not in proto
        assert "  optional Node child = 1;" in proto

    def test_projections_sharing_a_value_object_without_a_file(
        self, test_domain, tmp_path
    ):
        # A value object with no part_of that only projections use has no
        # cluster. It is written once under the top-level value_objects/
        # directory, and each projection imports it.
        test_domain.register(ShippingAddress)
        test_domain.register(CustomerCard)
        test_domain.register(CustomerReport)
        test_domain.init(traverse=False)
        write_schemas(test_domain.to_ir(), tmp_path, fmt="protobuf")
        files = _assert_valid_proto_tree(tmp_path / "schemas")

        vo_path = "value_objects/ShippingAddress.v1.proto"
        assert files[vo_path]["messages"] == ["ShippingAddress"]
        vo_text = (tmp_path / "schemas" / vo_path).read_text()
        assert "  optional string city = 1;" in vo_text

        card = files["projections/CustomerCard.v1.proto"]
        report = files["projections/CustomerReport.v1.proto"]
        assert card["messages"] == ["CustomerCard"]
        assert report["messages"] == ["CustomerReport"]
        assert card["imports"] == [vo_path]
        assert report["imports"] == [vo_path]

    def test_entities_referring_to_each_other_do_not_import_in_a_cycle(self, tmp_path):
        root = {
            "element_type": "AGGREGATE",
            "name": "Root",
            "fqn": "app.Root",
            "fields": {
                "id": _f("Identifier", identifier=True),
                "x": _vo_field("app.X", kind="has_one"),
            },
        }
        x = {
            "element_type": "ENTITY",
            "name": "X",
            "fqn": "app.X",
            "fields": {"y": _vo_field("app.Y", kind="has_one")},
        }
        y = {
            "element_type": "ENTITY",
            "name": "Y",
            "fqn": "app.Y",
            "fields": {"xs": _vo_field("app.X", kind="has_many")},
        }
        ir = {
            "clusters": {
                "app.Root": {
                    "aggregate": root,
                    "entities": {"app.X": x, "app.Y": y},
                }
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        files = _assert_valid_proto_tree(tmp_path / "schemas")

        x_path = "Root/entities/X.v1.proto"
        y_path = "Root/entities/Y.v1.proto"
        assert files[x_path]["imports"] == []
        assert files[x_path]["messages"] == ["X", "X.Y"]
        assert files[y_path]["imports"] == []
        assert files[y_path]["messages"] == ["Y", "Y.X"]
        # Root is outside the cycle, so it still imports X.
        assert files["Root/aggregates/Root.v1.proto"]["imports"] == [x_path]

    def test_timestamp_resolves_from_the_root_in_a_google_package(self, tmp_path):
        agg = {
            "element_type": "AGGREGATE",
            "name": "Calendar",
            "fqn": "integrations.google.cal.Calendar",
            "fields": {
                "synced_at": _f("DateTime"),
                "visits": _f("Dict", content_type="DateTime"),
            },
        }
        ir = {"clusters": {agg["fqn"]: {"aggregate": agg}}, "projections": {}}
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/Calendar/aggregates/Calendar.v1.proto").read_text()
        assert "  optional .google.protobuf.Timestamp synced_at = 1;" in text
        assert "  map<string, .google.protobuf.Timestamp> visits = 2;" in text

    def test_file_with_several_imports_lists_them_sorted(self, tmp_path):
        address = {
            "element_type": "VALUE_OBJECT",
            "name": "Address",
            "fqn": "app.Address",
            "fields": {"city": _f("String")},
        }
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "app.Money",
            "fields": {"amount": _f("Float")},
        }
        line = {
            "element_type": "ENTITY",
            "name": "Line",
            "fqn": "app.Line",
            "fields": {"qty": _f("Integer")},
        }
        order = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "app.Order",
            "fields": {
                "total": _vo_field("app.Money"),
                "ship_to": _vo_field("app.Address"),
                "lines": _vo_field("app.Line", kind="has_many"),
                "placed_at": _f("DateTime"),
            },
        }
        ir = {
            "clusters": {
                "app.Order": {
                    "aggregate": order,
                    "entities": {"app.Line": line},
                    "value_objects": {"app.Address": address, "app.Money": money},
                }
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        files = _assert_valid_proto_tree(tmp_path / "schemas")
        assert files["Order/aggregates/Order.v1.proto"]["imports"] == [
            "Order/entities/Line.v1.proto",
            "Order/value_objects/Address.v1.proto",
            "Order/value_objects/Money.v1.proto",
            _TIMESTAMP_IMPORT,
        ]

    def test_fqn_without_a_module_uses_the_protean_package(self, tmp_path):
        money = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "Money",
            "fields": {"amount": _f("Float")},
        }
        order = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "Order",
            "fields": {"total": _vo_field("Money")},
        }
        ir = {
            "clusters": {
                "Order": {"aggregate": order, "value_objects": {"Money": money}}
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        _assert_valid_proto_tree(tmp_path / "schemas")
        text = (tmp_path / "schemas/Order/aggregates/Order.v1.proto").read_text()
        assert "package protean;" in text
        assert "  optional .protean.Money total = 1;" in text

    @pytest.mark.parametrize("fmt", ["json", "avro", "protobuf"])
    def test_two_elements_with_one_path_raise(self, tmp_path, fmt):
        agg = {
            "element_type": "AGGREGATE",
            "name": "Order",
            "fqn": "app.Order",
            "fields": {"id": _f("Identifier", identifier=True)},
        }
        first = {
            "element_type": "VALUE_OBJECT",
            "name": "Money",
            "fqn": "a.Money",
            "fields": {"amount": _f("Float")},
        }
        second = {**first, "fqn": "b.Money"}
        ir = {
            "clusters": {
                "app.Order": {
                    "aggregate": agg,
                    "value_objects": {"a.Money": first, "b.Money": second},
                }
            },
            "projections": {},
        }
        with pytest.raises(ValueError) as exc:
            write_schemas(ir, tmp_path, fmt=fmt)
        assert "a.Money, b.Money" in str(exc.value)
        assert "Order/value_objects/Money.v1." in str(exc.value)


class TestRelativeSchemaPath:
    def test_cluster_member_and_projection_paths(self):
        ir = {
            "clusters": {
                "app.Order": {
                    "aggregate": {"fqn": "app.Order"},
                    "value_objects": {"app.Money": {}},
                }
            }
        }
        money = {"element_type": "VALUE_OBJECT", "name": "Money", "__version__": 3}
        dash = {"element_type": "PROJECTION", "name": "Dash"}
        assert _relative_schema_path("app.Money", money, ir, "proto") == (
            PurePosixPath("Order/value_objects/Money.v3.proto")
        )
        assert _relative_schema_path("app.Dash", dash, ir, "json") == (
            PurePosixPath("projections/Dash.v1.json")
        )

    def test_element_outside_any_cluster_uses_its_short_name(self):
        loose = {"element_type": "EVENT", "name": "Loose"}
        assert _relative_schema_path("app.Loose", loose, {}, "avsc") == (
            PurePosixPath("Loose/events/Loose.v1.avsc")
        )


EPOCH_DAY = datetime.date(1970, 1, 1)


class Meter(Aggregate):
    count: int = 0
    named: str = "x"
    off: bool = False
    odd: str | None = "a"
    opt: str | None = None
    tags: list[str] = field(default_factory=list)
    readings = HasMany("MeterReading")


class MeterReading(Entity, part_of=Meter):
    value: float
    meter = Reference(Meter)


class MeterRead(Event, part_of=Meter):
    before_epoch: datetime.date = datetime.date(1969, 12, 31)
    day: datetime.date = datetime.date(2020, 1, 1)
    day_or_none: datetime.date | None = datetime.date(2020, 1, 1)
    naive: datetime.datetime = datetime.datetime(2020, 1, 1, 10)
    offset = DateTime(default="2020-01-01T10:00:00+05:00")
    old: datetime.datetime | None = datetime.datetime(1960, 1, 1, 0, 0, 0, 500000)
    text_number = Integer(default="7")


class TestNullBranchOfABuiltDomain:
    """Only a field that accepts ``None``, or a reference, gets a null branch."""

    @pytest.fixture
    def ir(self, test_domain):
        for cls in (Meter, MeterReading, MeterRead):
            test_domain.register(cls)
        test_domain.init(traverse=False)
        return test_domain.to_ir()

    @staticmethod
    def _avro_fields(ir, cls) -> dict[str, dict[str, Any]]:
        return {f["name"]: f for f in generate_avro_schemas(ir)[fqn(cls)]["fields"]}

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("count", {"type": "long", "default": 0}),
            ("named", {"type": "string", "default": "x"}),
            ("off", {"type": "boolean", "default": False}),
            ("odd", {"type": ["string", "null"], "default": "a"}),
            ("opt", {"type": ["null", "string"], "default": None}),
            ("tags", {"type": {"type": "array", "items": "string"}}),
        ],
    )
    def test_avro(self, ir, name, expected):
        assert self._avro_fields(ir, Meter)[name] == {"name": name, **expected}

    def test_avro_has_many_has_no_null_branch_and_no_default(self, ir):
        readings = self._avro_fields(ir, Meter)["readings"]

        assert set(readings) == {"name", "type"}
        assert readings["type"]["type"] == "array"

    def test_avro_reference_keeps_its_null_branch(self, ir):
        expected = {"name": "meter", "type": ["null", "string"], "default": None}
        nested = self._avro_fields(ir, Meter)["readings"]["type"]["items"]

        assert self._avro_fields(ir, MeterReading)["meter"] == expected
        assert expected in nested["fields"]

    def test_protobuf(self, ir, tmp_path):
        write_schemas(ir, tmp_path, fmt="protobuf")
        (meter,) = tmp_path.rglob("Meter.v1.proto")
        (reading,) = tmp_path.rglob("MeterReading.v1.proto")
        fields = {
            line.split(" = ")[0].strip()
            for line in (meter.read_text("utf-8") + reading.read_text("utf-8")).split(
                "\n"
            )
            if " = " in line
        }

        assert {
            "int64 count",
            "string named",
            "bool off",
            "optional string odd",
            "optional string opt",
            "repeated string tags",
            "optional string meter",
        } <= fields

    @pytest.mark.parametrize(
        ("name", "avro_default", "value"),
        [
            ("before_epoch", -1, datetime.date(1969, 12, 31)),
            ("day", 18262, datetime.date(2020, 1, 1)),
            ("day_or_none", 18262, datetime.date(2020, 1, 1)),
            (
                "naive",
                "2020-01-01T10:00:00+00:00",
                datetime.datetime(2020, 1, 1, 10, tzinfo=datetime.UTC),
            ),
            (
                "offset",
                "2020-01-01T05:00:00+00:00",
                datetime.datetime(2020, 1, 1, 5, tzinfo=datetime.UTC),
            ),
            (
                "old",
                "1960-01-01T00:00:00.500000+00:00",
                datetime.datetime(1960, 1, 1, 0, 0, 0, 500000, tzinfo=datetime.UTC),
            ),
            ("text_number", 7, 7),
        ],
    )
    def test_a_reader_fills_an_absent_field_with_the_declared_default(
        self, ir, name, avro_default, value
    ):
        fastavro = pytest.importorskip("fastavro")
        schema = generate_avro_schemas(ir)[fqn(MeterRead)]
        entry = next(f for f in schema["fields"] if f["name"] == name)
        assert entry["default"] == avro_default

        writer = fastavro.parse_schema({**schema, "fields": []})
        reader = fastavro.parse_schema(schema)
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, writer, {})
        buffer.seek(0)
        read = fastavro.schemaless_reader(buffer, writer, reader)[name]

        # fastavro returns a default as the schema holds it, before the logical type.
        if isinstance(value, datetime.datetime):
            read = datetime.datetime.fromisoformat(read)
        elif isinstance(value, datetime.date):
            read = EPOCH_DAY + datetime.timedelta(days=read)
        assert read == value


MONEY = {
    "element_type": "VALUE_OBJECT",
    "name": "Money",
    "fqn": "app.Money",
    "fields": {
        "amount": _f("Decimal", precision=10, scale=2),
        "currency": _f("String", nullable=True, default="USD"),
        "note": _f("String", nullable=True),
        "on": _f("Date"),
    },
}
FEE = {"amount": "1.50", "currency": "EUR", "note": None, "on": "2020-01-01"}
AVRO_FEE = {"amount": "\x00\x96", "currency": "EUR", "note": None, "on": 18262}


def _list_of(content_type: str, *items: Any) -> dict[str, Any]:
    return _f("List", content_type=content_type, default=list(items))


def _dict_of(content_type: str, **items: Any) -> dict[str, Any]:
    return _f("Dict", content_type=content_type, default=items)


def _money(default: Any, kind: str = "value_object") -> dict[str, Any]:
    return {"kind": kind, "target": "app.Money", "default": default}


class TestAvroDefault:
    """The type and the default of each kind of field, from a v0.5.0 element."""

    @staticmethod
    def _entry(spec: dict[str, Any]) -> dict[str, Any]:
        index = {"app.Money": MONEY}
        element = _elem("E", {"f": spec})
        (entry,) = generate_avro_schema(element, all_elements=index)["fields"]
        del entry["name"]
        # The compatibility check reads this function, so it must match the schema.
        assert has_emittable_default(spec, index) is ("default" in entry)
        return entry

    @pytest.mark.parametrize(
        ("spec", "avro_type", "default"),
        [
            (_f("Integer", default=0), "long", 0),
            (_f("Boolean", default=False), "boolean", False),
            (_f("String", default=""), "string", ""),
            (_f("Float", default="1.5"), "double", 1.5),
            (_f("Decimal", default="1.5"), "string", "1.5"),
            (_f("DateTime", default=0), "string", "1970-01-01T00:00:00+00:00"),
            (
                _f("DateTime", default="1969-12-31T23:59:59.9995Z"),
                "string",
                "1969-12-31T23:59:59.999500+00:00",
            ),
            (
                _f("DateTime", default="1970-01-01T00:00:00+00:00:01"),
                "string",
                "1969-12-31T23:59:59+00:00",
            ),
            (_f("Integer", default=-(2**63)), "long", -(2**63)),
            (_f("String", default=5), "string", "5"),
        ],
    )
    def test_a_static_default_is_written(self, spec, avro_type, default):
        refuses, accepts = self._entry(spec), self._entry({**spec, "nullable": True})

        assert refuses == {"type": avro_type, "default": default}
        assert accepts == {"type": [avro_type, "null"], "default": default}

    @pytest.mark.parametrize(
        "spec",
        [
            _f("String"),
            _f("String", default=None),
            _f("String", default="<callable>"),
            _f("String", default=5.5),
            _f("String", default=True),
            _f("Decimal", precision=5, scale=1, default="1.25"),
            _f("Integer", default=2**63),
            _f("Integer", default=-(2**63) - 1),
            _f("Float", default=float("inf")),
            _f("Date", default="soon"),
            _f("DateTime", default="soon"),
        ],
        ids=[
            "absent",
            "none",
            "callable",
            "float-for-a-string",
            "boolean-for-a-string",
            "decimal-that-does-not-fit",
            "integer-over-64-bits",
            "integer-under-64-bits",
            "infinity",
            "date-that-does-not-parse",
            "datetime-that-does-not-parse",
        ],
    )
    def test_a_default_the_type_cannot_hold_is_left_out(self, spec):
        refuses, accepts = self._entry(spec), self._entry({**spec, "nullable": True})

        assert "default" not in refuses
        assert accepts == {"type": ["null", refuses["type"]], "default": None}

    @pytest.mark.parametrize(
        ("spec", "default"),
        [
            (_list_of("Date", "2020-01-01"), [18262]),
            (_list_of("Integer", 1, 2), [1, 2]),
            (_list_of("Decimal", "1.5"), ["1.5"]),
            (_list_of("String"), []),
            (_f("Set", content_type="String", default=["a"]), ["a"]),
            (
                _dict_of("DateTime", a="1970-01-01T00:00:01Z"),
                {"a": "1970-01-01T00:00:01+00:00"},
            ),
            (_money(FEE), AVRO_FEE),
            (_money([FEE], "value_object_list"), [AVRO_FEE]),
            (_money([FEE], "value_object_set"), [AVRO_FEE]),
            (_money({"a": FEE}, "value_object_dict"), {"a": AVRO_FEE}),
        ],
    )
    def test_a_nested_default_takes_the_inner_avro_types(self, spec, default):
        refuses, accepts = self._entry(spec), self._entry({**spec, "nullable": True})

        assert refuses["default"] == accepts["default"] == default
        assert accepts["type"] == [refuses["type"], "null"]

    @pytest.mark.parametrize(
        "spec",
        [
            _list_of("Date", "2020-01-01", "soon"),
            _list_of("String", 1),
            _list_of("Decimal", None),
            _f("List", content_type="String", default="ab"),
            _f("Dict", default={"a": 1}),
            _f("Dict", default=["a"]),
            _f("Dict", content_type="String", default={1: "a"}),
            _money("1.50"),
            _money({**FEE, "amount": "1.505"}),
            _money({**FEE, "note": "late"}),
            _money({**FEE, "currency": None}),
            _money({**FEE, "on": None}),
            _money([FEE, {}], "value_object_list"),
            _money(FEE, "value_object_list"),
            _money([FEE], "value_object_dict"),
            {**_money(FEE), "target": "app.Unknown"},
        ],
        ids=[
            "one-item-that-does-not-parse",
            "number-in-a-list-of-strings",
            "none-in-a-list",
            "text-for-a-list",
            "number-in-an-untyped-dict",
            "list-for-a-dict",
            "number-for-a-key",
            "text-for-a-value-object",
            "inner-decimal-that-does-not-fit",
            "text-in-a-null-first-union",
            "none-in-a-null-last-union",
            "none-in-a-field-that-refuses-it",
            "one-value-object-with-no-values",
            "value-object-for-a-list",
            "list-for-a-dict-of-value-objects",
            "value-object-that-the-index-lacks",
        ],
    )
    def test_a_nested_default_the_type_cannot_hold_is_left_out(self, spec):
        refuses, accepts = self._entry(spec), self._entry({**spec, "nullable": True})

        assert "default" not in refuses
        assert accepts == {"type": ["null", refuses["type"]], "default": None}

    @pytest.mark.parametrize(
        ("spec", "kept"),
        [
            (_list_of("String", "x"), False),
            (_list_of("String", "x", None), False),
            (_list_of("String", None), True),
            (_list_of("String"), True),
            (_dict_of("Integer", a=1), False),
            (_dict_of("Integer", a=None), True),
            (_dict_of("Integer"), True),
            (_money([FEE], "value_object_list"), False),
            (_money([None], "value_object_list"), True),
            (_money([], "value_object_list"), True),
        ],
    )
    def test_a_default_whose_items_accept_none_keeps_only_none_items(self, spec, kept):
        """Each item is a null-first union, and a default must match the first branch."""
        spec = {**spec, "content_nullable": True}
        refuses, accepts = self._entry(spec), self._entry({**spec, "nullable": True})

        inner = refuses["type"]
        assert (inner.get("items") or inner["values"])[0] == "null"
        if kept:
            assert refuses["default"] == accepts["default"] == spec["default"]
            assert accepts["type"] == [inner, "null"]
        else:
            assert "default" not in refuses
            assert accepts == {"type": ["null", inner], "default": None}

    @pytest.mark.parametrize(
        "spec",
        [
            _list_of("Date", "2020-01-01"),
            _f("Dict", default={"a": "x"}),
            _money({**FEE, "amount": "0.65"}),
        ],
    )
    def test_a_reader_can_write_back_a_nested_default(self, spec):
        fastavro = pytest.importorskip("fastavro")
        element = _elem("E", {"f": spec})
        schema = generate_avro_schema(element, all_elements={"app.Money": MONEY})
        writer = fastavro.parse_schema({**schema, "fields": []})
        reader = fastavro.parse_schema(schema)
        empty, written = io.BytesIO(), io.BytesIO()
        fastavro.schemaless_writer(empty, writer, {})
        empty.seek(0)

        read = fastavro.schemaless_reader(empty, writer, reader)
        # fastavro before 1.14 returns a ``bytes`` default as the schema's JSON
        # text, which its writer refuses.
        if "amount" in read["f"] and isinstance(read["f"]["amount"], str):
            read["f"]["amount"] = read["f"]["amount"].encode("latin-1")
        fastavro.schemaless_writer(written, reader, read)
        written.seek(0)

        expected = {
            "List": [datetime.date(2020, 1, 1)],
            "Dict": {"a": "x"},
            "Money": {
                "amount": Decimal("0.65"),
                "currency": "EUR",
                "note": None,
                "on": datetime.date(2020, 1, 1),
            },
        }[spec.get("type", "Money")]
        assert fastavro.schemaless_reader(written, reader) == {"f": expected}

    @staticmethod
    def _linked(target: str, default: Any, **attrs: Any) -> dict[str, Any]:
        return {
            "kind": "value_object",
            "target": target,
            "nullable": True,
            "default": default,
            **attrs,
        }

    @staticmethod
    def _record_fields(index: dict[str, Any], fqn: str) -> dict[str, Any]:
        """Return the fields of a record's schema, once fastavro parses it."""
        fastavro = pytest.importorskip("fastavro")
        schema = generate_avro_schema(index[fqn], all_elements=index)
        fastavro.parse_schema(schema)
        return {f["name"]: f for f in schema["fields"]}

    @pytest.mark.parametrize(
        ("kind", "default"),
        [
            ("value_object", {"child": None}),
            ("value_object", {"child": {"child": None}}),
            ("value_object_list", [{"child": None}]),
            ("value_object_dict", {"a": {"child": None}}),
        ],
    )
    def test_a_default_that_holds_its_own_field_falls_back_to_null(self, kind, default):
        child = self._linked("app.Node", default, kind=kind)
        index = {"app.Node": _elem("Node", {"child": child})}

        entry = self._record_fields(index, "app.Node")["child"]

        assert entry["type"][0] == "null"
        assert entry["default"] is None
        assert has_emittable_default(child, index) is True

    @pytest.mark.parametrize(
        ("kind", "default"),
        [
            ("value_object_list", [{"child": []}]),
            ("value_object_dict", {"a": {"child": {}}}),
        ],
    )
    def test_a_default_that_ends_in_an_empty_collection_is_kept(self, kind, default):
        child = self._linked("app.Node", default, kind=kind)
        index = {"app.Node": _elem("Node", {"child": child})}

        entry = self._record_fields(index, "app.Node")["child"]

        assert entry["type"][1] == "null"
        assert entry["default"] == default

    def test_a_self_reference_that_refuses_none_gets_no_default(self):
        child = self._linked("app.Node", {"child": None}, nullable=False)
        index = {"app.Node": _elem("Node", {"child": child})}

        assert "default" not in self._record_fields(index, "app.Node")["child"]
        assert has_emittable_default(child, index) is False

    def test_defaults_that_need_each_other_fall_back_to_null(self):
        # Each default holds a value for the other record's field. Entry from
        # either record gives both fields the same order.
        b = self._linked("app.B", {"a": {"b": None}})
        a = self._linked("app.A", {"b": None})
        index = {
            "app.A": _elem("A", {"b": b}),
            "app.B": _elem("B", {"a": a}),
        }

        for name, link in (("app.A", "b"), ("app.B", "a")):
            entry = self._record_fields(index, name)[link]
            assert entry["type"][0] == "null"
            assert entry["default"] is None

    def test_a_field_outside_the_cycle_keeps_its_default(self):
        child = self._linked("app.Node", {"child": None})
        index = {
            "app.Node": _elem("Node", {"child": child}),
            "app.Tree": _elem(
                "Tree",
                {"root": self._linked("app.Node", {"child": None})},
            ),
        }

        root = self._record_fields(index, "app.Tree")["root"]

        assert root["type"][1] == "null"
        assert root["type"][0]["fields"][0]["type"] == ["null", "app.Node"]
        assert root["default"] == {"child": None}

    @pytest.mark.parametrize("cyclic_tail", [False, True])
    def test_a_chain_of_nested_defaults_is_encoded_in_bounded_steps(
        self, monkeypatch, cyclic_tail
    ):
        # Without reuse of finished defaults, each link doubles the encoding steps.
        links = 18
        tail = (
            self._linked(f"app.L{links}", {"next": None})
            if cyclic_tail
            else _f("String", nullable=True)
        )
        index = {f"app.L{links}": _elem(f"L{links}", {"next": tail})}
        default: dict[str, Any] = {"next": None}
        for i in reversed(range(links)):
            link = self._linked(f"app.L{i + 1}", default)
            index[f"app.L{i}"] = _elem(f"L{i}", {"next": link})
            default = {"next": default}
        calls = []
        encode = avro._record_default
        monkeypatch.setattr(
            avro, "_record_default", lambda *args: calls.append(1) or encode(*args)
        )

        first = index["app.L0"]["fields"]["next"]

        assert has_emittable_default(first, index) is True
        assert len(calls) <= links**2

    def test_a_finished_default_still_counts_as_part_of_a_later_cycle(self):
        # ``B.a`` and ``A.back`` need each other, so each has no default. ``Root``
        # finishes ``B.a`` first. ``B.alt`` then needs ``A.back``, which has to see
        # that cycle although ``B.a`` is finished.
        a_back = self._linked("app.B", {"a": None, "alt": None})
        b_a = self._linked("app.A", {"back": {"a": None, "alt": None}})
        b_alt = self._linked("app.A", {"back": None})
        index = {
            "app.A": _elem("A", {"back": a_back}),
            "app.B": _elem("B", {"a": b_a, "alt": b_alt}),
            "app.Root": _elem(
                "Root",
                {"b": self._linked("app.B", {"a": None, "alt": {"back": None}})},
            ),
        }

        root = self._record_fields(index, "app.Root")["b"]
        members = {f["name"]: f for f in root["type"][0]["fields"]}

        assert root["default"] == {"a": None, "alt": {"back": None}}
        assert members["a"]["default"] is None
        assert members["alt"]["default"] == {"back": None}

    def test_an_identifier_default_is_the_text_the_domain_writes(self, test_domain):
        class Ticket(Aggregate):
            batch = Identifier(default=5)

        test_domain.register(Ticket)
        test_domain.init(traverse=False)
        schema = generate_avro_schemas(test_domain.to_ir())[fqn(Ticket)]
        batch = next(f for f in schema["fields"] if f["name"] == "batch")

        assert batch["default"] == Ticket().to_dict()["batch"] == "5"

    def test_a_required_nullable_field_gets_no_default(self):
        spec = _f("String", required=True, nullable=True, default="a")

        assert self._entry(spec) == {"type": ["null", "string"]}

    def test_a_reference_defaults_to_null(self):
        assert self._entry({"kind": "reference", "target": "app.Order"}) == {
            "type": ["null", "string"],
            "default": None,
        }


def _older_ir(ir_version: str | None) -> dict[str, Any]:
    """Return an IR with no ``nullable`` key, as a version before v0.5.0 writes it."""
    fields = {
        "id": _f("String", identifier=True),
        "name": _f("String", required=True),
        "note": _f("String"),
        "lines": {"kind": "has_many", "target": "app.Line"},
        "owner": {"kind": "reference", "target": "app.Owner"},
        "size": {"kind": "standard", "shared_type": "app.Size"},
    }
    ir = {
        "shared_types": {"app.Size": {"name": "Size", "type": "Integer", "default": 0}},
        "clusters": {
            "app.Order": {
                "aggregate": {
                    "element_type": "AGGREGATE",
                    "name": "Order",
                    "fqn": "app.Order",
                    "fields": fields,
                },
                "entities": {
                    "app.Line": {
                        "element_type": "ENTITY",
                        "name": "Line",
                        "fqn": "app.Line",
                        "fields": {"sku": _f("String")},
                    }
                },
            }
        },
        "projections": {},
    }
    return ir if ir_version is None else {"ir_version": ir_version, **ir}


class TestNullBranchFromAnOlderIR:
    """An IR older than v0.5.0 does not record which fields accept ``None``."""

    @staticmethod
    def _generate(ir: dict[str, Any], tmp_path: Path, fmt: str) -> Path:
        ir_file = tmp_path / "ir.json"
        ir_file.write_text(json.dumps(ir), encoding="utf-8")
        args = ["schema", "generate", f"--ir={ir_file}", f"--output={tmp_path}"]
        result = CliRunner().invoke(app, [*args, "--format", fmt])
        assert result.exit_code == 0, result.output
        return tmp_path / "schemas" / "Order"

    @staticmethod
    def _null_branches(folder: Path, fmt: str) -> dict[str, bool]:
        """Return whether each field of the written Order schema has a null branch."""
        ext = {"json": "json", "avro": "avsc", "protobuf": "proto"}[fmt]
        text = (folder / "aggregates" / f"Order.v1.{ext}").read_text("utf-8")
        if fmt == "json":
            return {
                name: "anyOf" in prop
                for name, prop in json.loads(text)["properties"].items()
            }
        if fmt == "avro":
            return {
                f["name"]: isinstance(f["type"], list)
                for f in json.loads(text)["fields"]
            }
        lines = re.findall(r"^  (optional )?.*?(\w+) = \d+;$", text, re.MULTILINE)
        return {name: bool(label) for label, name in lines}

    @pytest.mark.parametrize("ir_version", ["0.4.0", None])
    @pytest.mark.parametrize("fmt", ["json", "avro", "protobuf", "all"])
    def test_an_optional_field_gets_one(self, tmp_path, ir_version, fmt):
        folder = self._generate(_older_ir(ir_version), tmp_path, fmt)

        for each in ("json", "avro", "protobuf") if fmt == "all" else (fmt,):
            assert self._null_branches(folder, each) == {
                "id": False,
                "lines": False,
                "name": False,
                "note": True,
                "owner": True,
                "size": True,
            }

    def test_a_recorded_false_stays(self):
        ir = _older_ir("0.4.0")
        fields = ir["clusters"]["app.Order"]["aggregate"]["fields"]
        fields["note"]["nullable"] = False

        assert generate_schemas(ir)["app.Order"]["properties"]["note"] == {
            "type": "string"
        }

    @pytest.mark.parametrize("fmt", ["json", "avro", "protobuf"])
    def test_a_v0_5_0_ir_with_no_nullable_key_gives_none(self, tmp_path, fmt):
        folder = self._generate(_older_ir("0.5.0"), tmp_path, fmt)

        assert self._null_branches(folder, fmt) == {
            "id": False,
            "lines": False,
            "name": False,
            "note": False,
            "owner": True,
            "size": False,
        }

    def test_the_whole_ir_functions_read_it_the_same_way(self):
        ir = _older_ir("0.4.0")
        before = json.dumps(ir)

        order = generate_schemas(ir)["app.Order"]
        avro = {f["name"]: f for f in generate_avro_schemas(ir)["app.Order"]["fields"]}
        with pytest.warns(RemovedInProtean021Warning):
            proto = generate_proto_schemas(ir)["app.Order"]

        nullable_string = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        assert order["properties"]["note"] == nullable_string
        assert order["$defs"]["app.Line"]["properties"]["sku"] == nullable_string
        assert avro["note"]["type"] == ["null", "string"]
        assert avro["size"] == {"name": "size", "type": ["long", "null"], "default": 0}
        assert set(avro["lines"]) == {"name", "type"}
        assert "  optional string note = " in proto
        assert "  optional string sku = 1;" in proto
        assert json.dumps(ir) == before
