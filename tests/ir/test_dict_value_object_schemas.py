import datetime
import decimal
import enum
import io
import json
import re
import uuid
from typing import Any

import fastavro
import jsonschema
import pytest

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean._deprecation import RemovedInProtean021Warning
from protean.domain import Domain
from protean.fields import FieldSpec, auto, field
from protean.ir import load_schema
from protean.ir.diff import classify_changes, diff_ir
from protean.ir.generators.avro import generate_avro_schema, generate_avro_schemas
from protean.ir.generators.protobuf import (
    _map_entry_name,
    generate_proto_schema,
    generate_proto_schemas,
)
from protean.ir.generators.schema import (
    _build_flat_elements,
    generate_element_schema,
    generate_schemas,
)
from protean.ir.generators.schema_writer import write_schemas
from protean.utils import fqn
from tests.ir.support.type_namespace import field_namespace


class Address(ValueObject, part_of="Contact"):
    street: str = field(max_length=255)
    city: str = field(max_length=100)


class Contact(Aggregate):
    contact_id: str = auto(identifier=True)
    address_book: dict[str, Address] = field(default_factory=dict)
    tags: dict[str, Any] | list[Any] = field(default_factory=dict)
    notes = FieldSpec(dict, default=dict)


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    address_book: dict[str, Address] = field(default_factory=dict)
    shipping_address: Address | None = None


class Phone(ValueObject):
    number: str = field(max_length=20)


class Directory(Aggregate):
    directory_id: str = auto(identifier=True)
    phones: dict[str, Phone] = field(default_factory=dict)


class Courier(Aggregate):
    # ``depot`` sorts before ``drops``, so the plain field defines the Avro
    # record and the dict's values refer to it by full name.
    courier_id: str = auto(identifier=True)
    depot: Address | None = None
    drops: dict[str, Address] = field(default_factory=dict)


class Score(Aggregate):
    score_id: str = auto(identifier=True)
    counts: dict[str, int] = field(default_factory=dict)


class Level(enum.Enum):
    LOW = 1
    HIGH = 2


class Gauge(Aggregate):
    gauge_id: str = auto(identifier=True)
    blobs: dict[str, bytes] = field(default_factory=dict)
    costs: dict[str, decimal.Decimal] = field(default_factory=dict)
    flags: dict[str, bool] = field(default_factory=dict)
    levels: dict[str, Level] = field(default_factory=dict)
    notes: dict[str, Any] = field(default_factory=dict)
    ratios: dict[str, float] = field(default_factory=dict)
    seen: dict[str, datetime.datetime] = field(default_factory=dict)
    tokens: dict[str, uuid.UUID] = field(default_factory=dict)


class LedgerEntry(ValueObject):
    note: str = field(max_length=50)


class Account(Aggregate):
    # protoc names the hidden entry message of the ``ledger`` map
    # ``LedgerEntry``, the same name as the value object.
    account_id: str = auto(identifier=True)
    ledger: dict[str, LedgerEntry] = field(default_factory=dict)
    primary: LedgerEntry | None = None


@pytest.fixture
def flat(test_domain):
    test_domain.register(Address)
    test_domain.register(Contact)
    test_domain.register(Customer)
    # Registered without ``part_of``: Phone joins Directory's cluster only
    # through the ``Dict`` field.
    test_domain.register(Phone)
    test_domain.register(Directory)
    test_domain.register(Courier)
    test_domain.register(Score)
    test_domain.register(Gauge)
    test_domain.register(LedgerEntry)
    test_domain.register(Account)
    test_domain.init(traverse=False)
    ir = test_domain.to_ir()
    return ir, _build_flat_elements(ir)


def _element(flat_index, cls):
    return flat_index[fqn(cls)]


class TestIRField:
    def test_typed_dict_carries_the_value_object_target(self, flat):
        _, index = flat
        field = _element(index, Contact)["fields"]["address_book"]
        assert field["kind"] == "value_object_dict"
        assert field["content_type"] == "Address"
        assert field["target"] == fqn(Address)

    def test_untyped_dict_holds_any_value_and_has_no_target(self, flat):
        _, index = flat
        field = _element(index, Contact)["fields"]["tags"]
        assert field["kind"] == "standard"
        assert field["content_type"] == "Any"
        assert "target" not in field

    def test_dict_function_with_no_value_type_records_none(self, flat):
        _, index = flat
        field = _element(index, Contact)["fields"]["notes"]
        assert field["kind"] == "standard"
        assert "content_type" not in field
        assert "target" not in field

    def test_dict_only_value_object_joins_the_cluster(self, flat):
        ir, index = flat
        cluster = ir["clusters"][fqn(Directory)]
        assert list(cluster["value_objects"]) == [fqn(Phone)]
        assert set(index[fqn(Phone)]["fields"]) == {"number"}

    def test_dict_of_a_non_value_object_has_no_target(self, flat):
        _, index = flat
        field = _element(index, Score)["fields"]["counts"]
        assert field["content_type"] == "Integer"
        assert "target" not in field

    def test_ir_validates_against_the_bundled_schema(self, flat):
        ir, _ = flat
        jsonschema.validate(ir, load_schema())

    def test_bundled_schema_declares_dict_content_type_and_target(self):
        properties = load_schema()["$defs"]["field_value_object_dict"]["properties"]
        assert properties["content_type"]["type"] == "string"
        assert properties["target"]["type"] == "string"
        assert properties["target"]["minLength"] == 1

    def test_bundled_schema_rejects_an_empty_dict_target(self, flat):
        ir, _ = flat
        ir["clusters"][fqn(Contact)]["aggregate"]["fields"]["address_book"][
            "target"
        ] = ""
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, load_schema())


class TestJsonSchema:
    def test_typed_dict_refers_to_the_value_object(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Contact), all_elements=index)
        assert schema["properties"]["address_book"] == {
            "additionalProperties": {"$ref": f"#/$defs/{fqn(Address)}"},
            "type": "object",
        }
        assert set(schema["$defs"][fqn(Address)]["properties"]) == {"street", "city"}

    def test_untyped_dict_stays_an_object(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Contact), all_elements=index)
        assert schema["properties"]["tags"] == {"type": "object"}
        assert schema["properties"]["notes"] == {"type": "object"}

    def test_map_values_validate_against_the_value_object(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Contact), all_elements=index)
        jsonschema.validate(
            {
                "contact_id": "c1",
                "address_book": {"home": {"street": "1 A", "city": "X"}},
            },
            schema,
        )
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(
                {"contact_id": "c1", "address_book": {"home": "1 A Street"}}, schema
            )
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(
                {"contact_id": "c1", "address_book": {"home": {"city": "X"}}},
                schema,
            )

    def test_dict_only_value_object_def_has_its_fields(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Directory), all_elements=index)
        assert schema["$defs"][fqn(Phone)]["properties"] == {
            "number": {"maxLength": 20, "minLength": 1, "type": "string"}
        }

    def test_dict_of_a_non_value_object_stays_an_object(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Score), all_elements=index)
        assert schema["properties"]["counts"] == {
            "additionalProperties": {"type": "integer"},
            "type": "object",
        }
        assert "$defs" not in schema

    def test_value_object_used_twice_has_one_def(self, flat):
        _, index = flat
        schema = generate_element_schema(_element(index, Customer), all_elements=index)
        assert list(schema["$defs"]) == [fqn(Address)]
        props = schema["properties"]
        assert props["address_book"]["additionalProperties"] == {
            "$ref": f"#/$defs/{fqn(Address)}"
        }
        assert props["shipping_address"]["anyOf"][0] == {
            "$ref": f"#/$defs/{fqn(Address)}"
        }


class TestAvro:
    def _field_type(self, schema, name):
        field = next(f for f in schema["fields"] if f["name"] == name)
        # A value object field accepts ``None``, and a dict field refuses it.
        if isinstance(field["type"], list):
            null, avro_type = field["type"]
            assert null == "null"
            return avro_type
        return field["type"]

    def test_typed_dict_is_a_map_of_the_value_object_record(self, flat):
        _, index = flat
        schema = generate_avro_schema(_element(index, Contact), all_elements=index)
        address_book = self._field_type(schema, "address_book")
        assert address_book["type"] == "map"
        record = address_book["values"]
        assert record["type"] == "record"
        assert record["name"] == "Address"
        assert [f["name"] for f in record["fields"]] == ["city", "street"]

    @pytest.mark.parametrize(
        ("aggregate", "name", "value_type"),
        [
            (Contact, "tags", "string"),
            (Contact, "notes", "string"),
            (Score, "counts", "long"),
        ],
        ids=["untyped-dict", "dict-function", "dict-of-integers"],
    )
    def test_dict_without_a_value_object_maps_its_content_type(
        self, flat, aggregate, name, value_type
    ):
        _, index = flat
        schema = generate_avro_schema(_element(index, aggregate), all_elements=index)
        assert self._field_type(schema, name) == {"type": "map", "values": value_type}

    def test_two_addresses_round_trip(self, flat):
        _, index = flat
        schema = generate_avro_schema(_element(index, Contact), all_elements=index)
        parsed = fastavro.parse_schema(schema)
        record = {
            "contact_id": "c1",
            "address_book": {
                "home": {"street": "1 Home Road", "city": "Pune"},
                "work": {"street": "2 Office Lane", "city": "Mumbai"},
            },
            "tags": {"vip": "yes"},
            "notes": {"door": "blue"},
        }
        buffer = io.BytesIO()
        fastavro.writer(buffer, parsed, [record])
        buffer.seek(0)
        assert list(fastavro.reader(buffer)) == [record]

    def test_value_object_used_twice_is_defined_once(self, flat):
        _, index = flat
        schema = generate_avro_schema(_element(index, Customer), all_elements=index)
        fastavro.parse_schema(schema)  # Raises on a duplicate record definition.
        address_book = self._field_type(schema, "address_book")
        shipping = self._field_type(schema, "shipping_address")
        # ``address_book`` sorts first, so it defines the record and
        # ``shipping_address`` refers to it by full name.
        assert address_book["values"]["type"] == "record"
        assert shipping == f"{address_book['values']['namespace']}.Address"
        assert json.dumps(schema).count('"type": "record"') == 2  # Customer, Address

    def test_dict_after_the_record_refers_to_it_by_full_name(self, flat):
        _, index = flat
        schema = generate_avro_schema(_element(index, Courier), all_elements=index)
        depot = self._field_type(schema, "depot")
        drops = self._field_type(schema, "drops")
        assert depot["type"] == "record"
        assert drops == {
            "type": "map",
            "values": f"{depot['namespace']}.Address",
        }
        parsed = fastavro.parse_schema(schema)
        record = {
            "courier_id": "c1",
            "depot": {"street": "1 Depot Road", "city": "Pune"},
            "drops": {"a": {"street": "2 Drop Lane", "city": "Mumbai"}},
        }
        buffer = io.BytesIO()
        fastavro.writer(buffer, parsed, [record])
        buffer.seek(0)
        assert list(fastavro.reader(buffer)) == [record]

    def test_dict_only_value_object_record_has_its_fields(self, flat):
        _, index = flat
        schema = generate_avro_schema(_element(index, Directory), all_elements=index)
        record = self._field_type(schema, "phones")["values"]
        assert record["namespace"] == schema["namespace"]
        assert record["fields"] == [{"name": "number", "type": "string"}]


class TestProtobuf:
    def test_typed_dict_is_a_map_of_the_value_object_message(self, flat):
        _, index = flat
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schema(_element(index, Contact), all_elements=index)
        assert re.search(
            r"^  map<string, Address> address_book = \d+;$", text, re.MULTILINE
        )
        assert text.count("message Address {") == 1

    @pytest.mark.parametrize(
        ("aggregate", "name", "value_type"),
        [
            (Contact, "tags", "string"),
            (Contact, "notes", "string"),
            (Score, "counts", "int64"),
        ],
        ids=["untyped-dict", "dict-function", "dict-of-a-non-value-object"],
    )
    def test_dict_without_a_value_object_maps_its_content_type(
        self, flat, aggregate, name, value_type
    ):
        _, index = flat
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schema(_element(index, aggregate), all_elements=index)
        assert re.search(
            rf"^  map<string, {value_type}> {name} = \d+;$", text, re.MULTILINE
        )

    def test_written_dict_of_scalars_is_a_map_of_the_value_type(self, flat, tmp_path):
        ir, _ = flat
        write_schemas(ir, tmp_path, fmt="protobuf")
        [path] = tmp_path.rglob("Gauge*.proto")
        text = path.read_text(encoding="utf-8")
        maps = re.findall(r"^  map<string, (\S+)> (\w+) = \d+;$", text, re.MULTILINE)
        assert {name: value_type for value_type, name in maps} == {
            "blobs": "bytes",
            "costs": "string",
            "flags": "bool",
            "levels": "int64",
            "notes": "string",
            "ratios": "double",
            "seen": ".google.protobuf.Timestamp",
            "tokens": "string",
        }
        assert 'import "google/protobuf/timestamp.proto";' in text

    def test_dict_of_datetimes_in_a_nested_value_object_imports_timestamp(self):
        log = {
            "element_type": "VALUE_OBJECT",
            "name": "Log",
            "fqn": "app.Log",
            "fields": {
                "seen": {
                    "kind": "standard",
                    "type": "Dict",
                    "content_type": "DateTime",
                }
            },
        }
        sampled = {
            "element_type": "EVENT",
            "name": "Sampled",
            "fqn": "app.Sampled",
            "fields": {"log": {"kind": "value_object", "target": "app.Log"}},
        }
        text = generate_proto_schema(
            sampled, all_elements={"app.Log": log}, import_path=lambda _: None
        )
        assert "    map<string, .google.protobuf.Timestamp> seen = 1;" in text
        assert 'import "google/protobuf/timestamp.proto";' in text

    def test_dict_of_an_unmapped_content_type_stays_a_string_map(self):
        bag = {
            "element_type": "AGGREGATE",
            "name": "Bag",
            "fqn": "app.Bag",
            "fields": {
                "items": {
                    "kind": "standard",
                    "type": "Dict",
                    "content_type": "Mystery",
                }
            },
        }
        text = generate_proto_schema(bag, import_path=lambda _: None)
        assert "  map<string, string> items = 1;" in text

    def test_value_object_used_twice_has_one_message(self, flat):
        _, index = flat
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schema(_element(index, Customer), all_elements=index)
        assert re.search(
            r"^  map<string, Address> address_book = \d+;$", text, re.MULTILINE
        )
        assert re.search(
            r"^  optional Address shipping_address = \d+;$", text, re.MULTILINE
        )
        assert text.count("message Address {") == 1

    def test_dict_only_value_object_message_has_its_fields(self, flat):
        _, index = flat
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schema(_element(index, Directory), all_elements=index)
        assert "message Phone {\n  string number = 1;\n}" in text

    def test_entry_named_value_object_is_written_by_full_name(self, flat):
        _, index = flat
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schema(_element(index, Account), all_elements=index)
        package = re.search(r"^package (\S+);$", text, re.MULTILINE).group(1)
        assert f"  map<string, .{package}.LedgerEntry> ledger = " in text
        assert f"  optional .{package}.LedgerEntry primary = " in text
        assert "message LedgerEntry {" in text

    def test_nested_entry_named_value_object_is_scoped_to_the_message(self):
        entry = {
            "element_type": "VALUE_OBJECT",
            "name": "LedgerEntry",
            "fqn": "app.LedgerEntry",
            "fields": {"note": {"kind": "standard", "type": "String"}},
        }
        book = {
            "element_type": "AGGREGATE",
            "name": "Book",
            "fqn": "app.Book",
            "fields": {"entry": {"kind": "value_object", "target": "app.LedgerEntry"}},
        }
        text = generate_proto_schema(
            book, all_elements={"app.LedgerEntry": entry}, import_path=lambda _: None
        )
        assert "  .app.Book.LedgerEntry entry = 1;" in text
        assert "  message LedgerEntry {" in text

    def test_entry_named_self_reference_names_the_main_message(self):
        entry = {
            "element_type": "VALUE_OBJECT",
            "name": "LedgerEntry",
            "fqn": "app.LedgerEntry",
            "fields": {"parent": {"kind": "value_object", "target": "app.LedgerEntry"}},
        }
        text = generate_proto_schema(entry, import_path=lambda _: None)
        assert "  .app.LedgerEntry parent = 1;" in text

    def test_written_dict_only_value_object_has_its_own_file(self, flat, tmp_path):
        ir, _ = flat
        written = write_schemas(ir, tmp_path, fmt="protobuf")
        phone = next(p for p in written if p.name == "Phone.v1.proto")
        assert "message Phone {\n  string number = 1;\n}" in phone.read_text()

    def test_written_file_imports_the_value_object_file(self, flat, tmp_path):
        ir, _ = flat
        written = write_schemas(ir, tmp_path, fmt="protobuf")
        contact = next(p for p in written if p.name == "Contact.v1.proto")
        address = next(p for p in written if p.name == "Address.v1.proto")
        text = contact.read_text()
        package = re.search(
            r"^package (\S+);$", address.read_text(), re.MULTILINE
        ).group(1)
        relative = address.relative_to(tmp_path / "schemas").as_posix()
        assert f'import "{relative}";' in text
        assert f"  map<string, .{package}.Address> address_book = " in text
        assert "message Address {" not in text

    def test_dict_reference_counts_towards_an_import_cycle(self, tmp_path):
        # X maps to Y through a typed dict and Y refers back to X. Importing
        # each other's files would be a cycle ``protoc`` rejects, so each file
        # defines the other as a nested message instead.
        x = {
            "element_type": "VALUE_OBJECT",
            "name": "X",
            "fqn": "app.X",
            "fields": {
                "ys": {"kind": "value_object_dict", "target": "app.Y"},
            },
        }
        y = {
            "element_type": "VALUE_OBJECT",
            "name": "Y",
            "fqn": "app.Y",
            "fields": {"x": {"kind": "value_object", "target": "app.X"}},
        }
        root = {
            "element_type": "AGGREGATE",
            "name": "Root",
            "fqn": "app.Root",
            "fields": {"id": {"kind": "standard", "type": "String"}},
        }
        ir = {
            "clusters": {
                "app.Root": {
                    "aggregate": root,
                    "value_objects": {"app.X": x, "app.Y": y},
                }
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        schemas = tmp_path / "schemas" / "Root" / "value_objects"
        x_text = (schemas / "X.v1.proto").read_text()
        y_text = (schemas / "Y.v1.proto").read_text()
        assert "import " not in x_text
        assert "import " not in y_text
        assert "  map<string, Y> ys = 1;" in x_text
        assert "  message Y {" in x_text
        assert "  message X {" in y_text

    def test_nested_value_object_named_like_a_map_entry_is_renamed(self, tmp_path):
        # Book maps to LedgerEntry through ``ledger`` and LedgerEntry refers
        # back to Book, so Book's file nests LedgerEntry. protoc also defines
        # ``Book.LedgerEntry`` for the ``ledger`` map, so the nested message
        # takes another name.
        entry = {
            "element_type": "VALUE_OBJECT",
            "name": "LedgerEntry",
            "fqn": "app.LedgerEntry",
            "fields": {"book": {"kind": "value_object", "target": "app.Book"}},
        }
        book = {
            "element_type": "VALUE_OBJECT",
            "name": "Book",
            "fqn": "app.Book",
            "fields": {
                "ledger": {"kind": "value_object_dict", "target": "app.LedgerEntry"},
                "latest": {"kind": "value_object", "target": "app.LedgerEntry"},
            },
        }
        root = {
            "element_type": "AGGREGATE",
            "name": "Root",
            "fqn": "app.Root",
            "fields": {"id": {"kind": "standard", "type": "String"}},
        }
        ir = {
            "clusters": {
                "app.Root": {
                    "aggregate": root,
                    "value_objects": {"app.Book": book, "app.LedgerEntry": entry},
                }
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        schemas = tmp_path / "schemas" / "Root" / "value_objects"
        book_text = (schemas / "Book.v1.proto").read_text()
        assert "import " not in book_text
        assert "  map<string, LedgerEntry_> ledger = 2;" in book_text
        assert "  optional LedgerEntry_ latest = 1;" in book_text
        assert "  message LedgerEntry_ {" in book_text
        assert "message LedgerEntry {" not in book_text

    def test_renamed_nested_message_skips_a_name_already_in_use(self, tmp_path):
        # Book nests both LedgerEntry and a value object already named
        # LedgerEntry_, so the renamed LedgerEntry takes yet another name.
        entry = {
            "element_type": "VALUE_OBJECT",
            "name": "LedgerEntry",
            "fqn": "app.LedgerEntry",
            "fields": {"book": {"kind": "value_object", "target": "app.Book"}},
        }
        other = {
            "element_type": "VALUE_OBJECT",
            "name": "LedgerEntry_",
            "fqn": "app.LedgerEntry_",
            "fields": {"book": {"kind": "value_object", "target": "app.Book"}},
        }
        book = {
            "element_type": "VALUE_OBJECT",
            "name": "Book",
            "fqn": "app.Book",
            "fields": {
                "ledger": {"kind": "value_object_dict", "target": "app.LedgerEntry"},
                "other": {"kind": "value_object", "target": "app.LedgerEntry_"},
            },
        }
        root = {
            "element_type": "AGGREGATE",
            "name": "Root",
            "fqn": "app.Root",
            "fields": {"id": {"kind": "standard", "type": "String"}},
        }
        ir = {
            "clusters": {
                "app.Root": {
                    "aggregate": root,
                    "value_objects": {
                        "app.Book": book,
                        "app.LedgerEntry": entry,
                        "app.LedgerEntry_": other,
                    },
                }
            },
            "projections": {},
        }
        write_schemas(ir, tmp_path, fmt="protobuf")
        schemas = tmp_path / "schemas" / "Root" / "value_objects"
        book_text = (schemas / "Book.v1.proto").read_text()
        assert "  map<string, LedgerEntry__> ledger = 1;" in book_text
        assert "  optional LedgerEntry_ other = 2;" in book_text
        assert book_text.count("  message LedgerEntry_ {") == 1
        assert book_text.count("  message LedgerEntry__ {") == 1

    def test_map_entry_name_follows_protoc(self):
        assert _map_entry_name("ledger") == "LedgerEntry"
        assert _map_entry_name("address_book") == "AddressBookEntry"
        assert _map_entry_name("_a__b1c") == "AB1cEntry"


class TestCompatibility:
    @staticmethod
    def _build(phone_fields):
        domain = Domain(name="Book")
        try:
            phone = type(
                "Phone",
                (ValueObject,),
                {"__module__": "book", **field_namespace(phone_fields)},
            )
            domain.register(phone)
            directory = type(
                "Directory",
                (Aggregate,),
                {
                    "__module__": "book",
                    **field_namespace(
                        {"phones": (dict[str, phone], field(default_factory=dict))}
                    ),
                },
            )
            domain.register(directory)
            domain.init(traverse=False)
            return domain.to_ir()
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_required_field_on_a_dict_only_value_object_breaks(self):
        left = self._build({"number": (str | None, None)})
        right = self._build({"number": (str | None, None), "zip": int})
        report = classify_changes(diff_ir(left, right), left, right)
        assert [
            (c.element_fqn, c.change_type, c.field_name)
            for c in report.breaking_changes
        ] == [("book.Phone", "required_field_added", "zip")]


def _clusters_holding(ir, vo_cls):
    return [
        agg_fqn
        for agg_fqn, cluster in ir["clusters"].items()
        if fqn(vo_cls) in cluster["value_objects"]
    ]


class Pebble(ValueObject):
    grain: str | None = None


class Seam(ValueObject):
    pebbles: dict[str, Pebble] = field(default_factory=dict)


class Core(ValueObject):
    name: str | None = None


class Vein(ValueObject):
    seam: Seam | None = None


class Rock(ValueObject):
    cores: dict[str, Core] = field(default_factory=dict)
    veins: dict[str, Vein] = field(default_factory=dict)


class Ore(ValueObject):
    name: str | None = None


class Lode(ValueObject):
    ore: Ore | None = None


class Quarry(Aggregate):
    quarry_id: str = auto(identifier=True)


class RockOfQuarry(ValueObject, part_of=Quarry):
    cores: dict[str, Core] = field(default_factory=dict)
    veins: dict[str, Vein] = field(default_factory=dict)


class LodeOfQuarry(ValueObject, part_of=Quarry):
    ore: Ore | None = None


class QuarryField(Aggregate):
    quarry_id: str = auto(identifier=True)
    rock: Rock | None = None
    lode: Lode | None = None


class Shaft(Entity, part_of="QuarryEntity"):
    rock: Rock | None = None
    lode: Lode | None = None


class QuarryEntity(Aggregate):
    quarry_id: str = auto(identifier=True)
    shaft: Shaft | None = field(via="quarry_entity_quarry_id", default=None)


class Mined(Event, part_of=Quarry):
    quarry_id: str | None = None
    rock: Rock | None = None
    lode: Lode | None = None


class Stock(Command, part_of=Quarry):
    quarry_id: str | None = None
    rocks: dict[str, Rock] = field(default_factory=dict)
    lodes: dict[str, Lode] = field(default_factory=dict)


def _held_by_aggregate_field(domain):
    domain.register(QuarryField)
    domain.register(Rock)
    domain.register(Lode)
    return QuarryField


def _held_by_entity_field(domain):
    domain.register(QuarryEntity)
    domain.register(Shaft)
    domain.register(Rock)
    domain.register(Lode)
    return QuarryEntity


def _held_by_part_of(domain):
    domain.register(Quarry)
    domain.register(RockOfQuarry)
    domain.register(LodeOfQuarry)
    return Quarry


def _held_by_message_field(domain):
    domain.register(Quarry)
    domain.register(Mined)
    domain.register(Rock)
    domain.register(Lode)
    return Quarry


def _held_by_message_dict(domain):
    domain.register(Quarry)
    domain.register(Stock)
    domain.register(Rock)
    domain.register(Lode)
    return Quarry


_PLACEMENTS = pytest.mark.parametrize(
    "place",
    [
        _held_by_aggregate_field,
        _held_by_entity_field,
        _held_by_part_of,
        _held_by_message_field,
        _held_by_message_dict,
    ],
    ids=["aggregate-field", "entity-field", "part-of", "message-field", "message-dict"],
)


def _register_nested(domain):
    for vo_cls in (Pebble, Seam, Core, Vein, Ore):
        domain.register(vo_cls)


class TestNestedValueObjectCluster:
    @_PLACEMENTS
    def test_nested_value_objects_join_the_holder_cluster(self, test_domain, place):
        aggregate = place(test_domain)
        _register_nested(test_domain)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        assert _clusters_holding(ir, Core) == [fqn(aggregate)]
        assert _clusters_holding(ir, Ore) == [fqn(aggregate)]

    def test_walk_follows_both_field_kinds_transitively(self, test_domain):
        _held_by_aggregate_field(test_domain)
        _register_nested(test_domain)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        assert list(ir["clusters"][fqn(QuarryField)]["value_objects"]) == sorted(
            fqn(cls) for cls in (Rock, Lode, Core, Ore, Vein, Seam, Pebble)
        )


class Peak(ValueObject):
    name: str | None = None


class Ridge(ValueObject):
    peak: Peak | None = None


class Range(ValueObject):
    ridge: Ridge | None = None


class Foothill(ValueObject):
    peak: Peak | None = None


class Highland(Aggregate):
    highland_id: str = auto(identifier=True)
    range: Range | None = None


class Lowland(Aggregate):
    lowland_id: str = auto(identifier=True)
    foothill: Foothill | None = None


class Crag(ValueObject):
    peak: Peak | None = None


class Bluff(ValueObject):
    peak: Peak | None = None


class Upland(Aggregate):
    upland_id: str = auto(identifier=True)
    crag: Crag | None = None


class Moor(Aggregate):
    moor_id: str = auto(identifier=True)
    bluff: Bluff | None = None


class TestWalkOrder:
    def test_walk_is_breadth_first(self, test_domain):
        # Depth-first from Highland would reach Peak through Range and Ridge
        # before Lowland's Foothill is visited.
        test_domain.register(Highland)
        test_domain.register(Lowland)
        for vo_cls in (Peak, Ridge, Range, Foothill):
            test_domain.register(vo_cls)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Peak) == [fqn(Lowland)]

    def test_walk_starts_in_placement_order(self, test_domain):
        # Upland places Crag before Moor places Bluff, and both hold Peak.
        # Bluff registers before Crag, so a walk that visits the last-placed
        # value object first, or one in registration order, gives Peak to Moor.
        test_domain.register(Upland)
        test_domain.register(Moor)
        for vo_cls in (Bluff, Crag, Peak):
            test_domain.register(vo_cls)
        test_domain.init(traverse=False)
        assert _clusters_holding(test_domain.to_ir(), Peak) == [fqn(Upland)]


class Node(ValueObject):
    name: str | None = None
    parent: "Node | None" = None


class Tree(Aggregate):
    tree_id: str = auto(identifier=True)
    root: Node | None = None


class TestSelfReference:
    @pytest.fixture
    def ir(self, test_domain):
        test_domain.register(Node)
        test_domain.register(Tree)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        return ir

    def test_self_reference_is_a_value_object_entry(self, ir):
        cluster = ir["clusters"][fqn(Tree)]
        assert list(cluster["value_objects"]) == [fqn(Node)]
        assert cluster["value_objects"][fqn(Node)]["fields"]["parent"] == {
            "kind": "value_object",
            "target": fqn(Node),
            "nullable": True,
        }

    def test_json_schema_refers_to_itself(self, ir):
        node = generate_schemas(ir)[fqn(Tree)]["$defs"][fqn(Node)]
        assert node["properties"]["parent"]["anyOf"][0] == {
            "$ref": f"#/$defs/{fqn(Node)}"
        }

    def test_avro_refers_to_the_record_by_full_name(self, ir):
        schema = generate_avro_schemas(ir)[fqn(Tree)]
        fastavro.parse_schema(schema)
        root = next(f for f in schema["fields"] if f["name"] == "root")
        _, record = root["type"]
        parent = next(f for f in record["fields"] if f["name"] == "parent")
        assert record["namespace"] == __name__
        assert parent["type"] == ["null", f"{__name__}.Node"]

    def test_protobuf_refers_to_the_message(self, ir):
        with pytest.warns(RemovedInProtean021Warning):
            text = generate_proto_schemas(ir)[fqn(Tree)]
        assert re.search(r"^  optional Node parent = \d+;$", text, re.MULTILINE)
        assert text.count("message Node {") == 1


class Shade(ValueObject):
    name: str | None = None


class Ghost(ValueObject):
    shade: Shade | None = None


class Haunt(Projection):
    haunt_id: str = auto(identifier=True)
    ghost: Ghost | None = None


class Charm(ValueObject):
    name: str | None = None


class Bracelet(ValueObject):
    charms: list[Charm] = field(default_factory=list)


class Jeweller(Aggregate):
    jeweller_id: str = auto(identifier=True)
    bracelet: Bracelet | None = None


class TestWalkReach:
    def test_projection_value_objects_stay_out_of_every_cluster(self, test_domain):
        for cls in (Shade, Ghost, Haunt, Quarry):
            test_domain.register(cls)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        assert _clusters_holding(ir, Ghost) == []
        assert _clusters_holding(ir, Shade) == []

    def test_list_on_a_placed_value_object_places_its_item(self, test_domain):
        for cls in (Charm, Bracelet, Jeweller):
            test_domain.register(cls)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        assert _clusters_holding(ir, Bracelet) == [fqn(Jeweller)]
        assert _clusters_holding(ir, Charm) == [fqn(Jeweller)]

    def test_shared_value_object_named_by_a_field_is_followed(self, test_domain):
        # Seam lies outside every domain's folder and Vein names it in a field,
        # so init() registers it, and its Pebble joins the cluster.
        for cls in (Vein, Pebble, QuarryField, Rock, Lode):
            test_domain.register(cls)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        assert _clusters_holding(ir, Vein) == [fqn(QuarryField)]
        assert _clusters_holding(ir, Seam) == [fqn(QuarryField)]
        assert _clusters_holding(ir, Pebble) == [fqn(QuarryField)]


class Line(ValueObject):
    sku: str | None = None


class Rate(ValueObject):
    code: str | None = None


class Geo(ValueObject):
    lat: float | None = None


class PriceBook(ValueObject):
    rates: dict[str, Rate] = field(default_factory=dict)
    geo: Geo | None = None


class Order(Aggregate):
    book: PriceBook | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    lines: dict[str, Line] = field(default_factory=dict)


class TestPriceBookReproduction:
    @pytest.fixture
    def ir(self, test_domain):
        for cls in (Line, Rate, Geo, PriceBook, Order):
            test_domain.register(cls)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)
        ir = test_domain.to_ir()
        jsonschema.validate(ir, load_schema())
        return ir

    def test_cluster_lists_every_nested_value_object(self, ir):
        cluster = ir["clusters"][fqn(Order)]
        assert list(cluster["value_objects"]) == sorted(
            fqn(cls) for cls in (Geo, Line, PriceBook, Rate)
        )
        assert cluster["value_objects"][fqn(PriceBook)]["fields"]["geo"] == {
            "kind": "value_object",
            "target": fqn(Geo),
            "nullable": True,
        }

    def test_json_schema_defines_each_value_object(self, ir):
        schemas = generate_schemas(ir)
        assert set(schemas[fqn(OrderPlaced)]["$defs"][fqn(Line)]["properties"]) == {
            "sku"
        }
        defs = schemas[fqn(Order)]["$defs"]
        assert set(defs[fqn(Rate)]["properties"]) == {"code"}
        assert set(defs[fqn(Geo)]["properties"]) == {"lat"}
        assert defs[fqn(PriceBook)]["properties"]["geo"]["anyOf"] == [
            {"$ref": f"#/$defs/{fqn(Geo)}"},
            {"type": "null"},
        ]

    @staticmethod
    def _avro_field(record, name):
        return next(f for f in record["fields"] if f["name"] == name)

    def test_avro_writes_each_value_object_record(self, ir):
        schemas = generate_avro_schemas(ir)
        for schema in schemas.values():
            fastavro.parse_schema(schema)
        line_map = self._avro_field(schemas[fqn(OrderPlaced)], "lines")["type"]
        assert [f["name"] for f in line_map["values"]["fields"]] == ["sku"]
        _, book = self._avro_field(schemas[fqn(Order)], "book")["type"]
        null, geo = self._avro_field(book, "geo")["type"]
        assert null == "null"
        assert (geo["name"], [f["name"] for f in geo["fields"]]) == ("Geo", ["lat"])
        rate_map = self._avro_field(book, "rates")["type"]
        assert [f["name"] for f in rate_map["values"]["fields"]] == ["code"]

    def test_protobuf_writes_each_value_object_message(self, ir):
        with pytest.warns(RemovedInProtean021Warning):
            schemas = generate_proto_schemas(ir)
        order = schemas[fqn(Order)]
        assert re.search(r"^  optional Geo geo = \d+;$", order, re.MULTILINE)
        assert re.search(r"message Geo \{\n  optional double lat = 1;\n\}", order)
        assert re.search(r"message Rate \{\n  optional string code = 1;\n\}", order)
        assert re.search(
            r"message Line \{\n  optional string sku = 1;\n\}",
            schemas[fqn(OrderPlaced)],
        )


class TestStringReference:
    @staticmethod
    def _build(by_name):
        domain = Domain(name="Tariff")
        try:
            rate = type(
                "Rate",
                (ValueObject,),
                {
                    "__module__": "tariff",
                    **field_namespace({"amount": (str | None, None)}),
                },
            )
            target = "Rate" if by_name else rate
            order = type(
                "Order",
                (Aggregate,),
                {
                    "__module__": "tariff",
                    **field_namespace(
                        {
                            "rates": (dict[str, target], field(default_factory=dict)),
                            "history": (list[target], field(default_factory=list)),
                        }
                    ),
                },
            )
            domain.register(order)
            # Registered without ``part_of``: Rate joins Order's cluster only
            # through the fields.
            domain.register(rate)
            domain.init(traverse=False)
            return domain.to_ir()
        finally:
            domain.close()

    @staticmethod
    def _fields(ir):
        return ir["clusters"]["tariff.Order"]["aggregate"]["fields"]

    @pytest.mark.no_test_domain
    def test_dict_entry_matches_the_class_form(self):
        by_name = self._fields(self._build(by_name=True))["rates"]
        by_class = self._fields(self._build(by_name=False))["rates"]

        assert by_name == by_class
        assert by_name == {
            "kind": "value_object_dict",
            "content_type": "Rate",
            "target": "tariff.Rate",
            "default": "<callable>",
        }

    @pytest.mark.no_test_domain
    def test_list_entry_matches_the_class_form(self):
        by_name = self._fields(self._build(by_name=True))["history"]
        by_class = self._fields(self._build(by_name=False))["history"]

        assert by_name == by_class
        assert by_name == {
            "kind": "value_object_list",
            "content_type": "Rate",
            "target": "tariff.Rate",
            "default": "<callable>",
        }

    @pytest.mark.no_test_domain
    def test_value_object_joins_the_cluster_as_in_the_class_form(self):
        by_name = self._build(by_name=True)["clusters"]["tariff.Order"]
        by_class = self._build(by_name=False)["clusters"]["tariff.Order"]

        assert list(by_name["value_objects"]) == ["tariff.Rate"]
        assert by_name["value_objects"] == by_class["value_objects"]


class TestStringReferenceOnOtherHolders:
    @staticmethod
    def _build(holder_base, by_name):
        domain = Domain(name="Tariff")
        rate = type(
            "Rate",
            (ValueObject,),
            {
                "__module__": "tariff",
                **field_namespace({"amount": (str | None, None)}),
            },
            part_of="Order",
        )
        target = "Rate" if by_name else rate
        holder = type(
            "Holder",
            (holder_base,),
            {
                "__module__": "tariff",
                **field_namespace(
                    {
                        "rates": (dict[str, target], field(default_factory=dict)),
                        "history": (list[target], field(default_factory=list)),
                    }
                ),
            },
            part_of="Order",
        )
        order = type(
            "Order",
            (Aggregate,),
            {
                "__module__": "tariff",
                **field_namespace({"holder": _holder_field(holder_base, holder)}),
            },
        )
        domain.register(order)
        domain.register(holder)
        domain.register(rate)
        domain.init(traverse=False)
        return domain.to_ir()["clusters"]["tariff.Order"]

    @pytest.mark.no_test_domain
    def test_value_object_holder_matches_the_class_form(self):
        by_name = self._build(ValueObject, by_name=True)
        by_class = self._build(ValueObject, by_name=False)

        holder = by_name["value_objects"]["tariff.Holder"]["fields"]
        assert holder["rates"]["content_type"] == "Rate"
        assert holder["history"]["content_type"] == "Rate"
        assert by_name["value_objects"] == by_class["value_objects"]

    @pytest.mark.no_test_domain
    def test_entity_holder_matches_the_class_form(self):
        by_name = self._build(Entity, by_name=True)
        by_class = self._build(Entity, by_name=False)

        holder = by_name["entities"]["tariff.Holder"]["fields"]
        assert holder["rates"]["content_type"] == "Rate"
        assert holder["history"]["content_type"] == "Rate"
        assert by_name["entities"] == by_class["entities"]
        assert by_name["value_objects"] == by_class["value_objects"]


def _holder_field(holder_base, holder):
    if holder_base is Entity:
        return list[holder], field(default_factory=list)
    return holder | None, None
