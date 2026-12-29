"""Avro and Protobuf output of a collection whose item or value type is a union with ``None``."""

import io
import json
from typing import Any

import pytest
from typer.testing import CliRunner

from protean import Aggregate, Event, ValueObject
from protean._deprecation import RemovedInProtean021Warning
from protean.cli import app
from protean.domain import Domain
from protean.fields import field
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.protobuf import generate_proto_schema, generate_proto_schemas
from protean.ir.generators.schema_writer import write_all_schemas, write_schemas
from protean.utils import fqn

pytestmark = pytest.mark.no_test_domain

type MaybeText = str | None


class Gem(ValueObject):
    name: str


class Setting(ValueObject):
    stones: list[Gem | None]
    marks: list[str | None]


class Vault(Aggregate):
    name: str


class Stored(Event, part_of=Vault):
    tags: list[str | None]
    nums: set[int | None]
    gems: list[Gem | None]
    gem_set: set[Gem | None]
    by_key: dict[str, Gem | None]
    counts: dict[str, int | None]


class Noted(Event, part_of=Vault):
    notes: list[str | None] | None = None
    aliased: list[MaybeText]


class Mounted(Event, part_of=Vault):
    setting: Setting


class Sealed(Event, part_of=Vault):
    plain: list[str]
    plain_gems: list[Gem]
    plain_by_key: dict[str, Gem]


class Loose(Event, part_of=Vault):
    anything: list[Any] = field(default_factory=list)
    mapping: dict[str, Any] | list[Any] = field(default_factory=dict)


class ListHeld(Event, part_of=Vault):
    held: list[str | None]


class SetHeld(Event, part_of=Vault):
    held: set[int | None]


class GemListHeld(Event, part_of=Vault):
    held: list[Gem | None]


class GemSetHeld(Event, part_of=Vault):
    held: set[Gem | None]


class CountDictHeld(Event, part_of=Vault):
    held: dict[str, int | None]


class GemDictHeld(Event, part_of=Vault):
    held: dict[str, Gem | None]


class AliasHeld(Event, part_of=Vault):
    held: list[MaybeText]


class Archived(Event, part_of=Vault):
    """It sorts before ``ListHeld``."""

    plain: list[str]


GEM_RECORD = {
    "type": "record",
    "name": "Gem",
    "namespace": __name__,
    "fields": [{"name": "name", "type": "string"}],
}


def _domain(*classes):
    domain = Domain(name="Nullable Items")
    for cls in (Gem, Vault, *classes):
        domain.register(cls)
    domain.init(traverse=False)
    return domain


def _ir(*classes):
    domain = _domain(*classes)
    try:
        return domain.to_ir()
    finally:
        domain.close()


def _avro_types(event_cls, *others):
    schema = generate_avro_schemas(_ir(event_cls, *others))[fqn(event_cls)]
    return {field["name"]: field["type"] for field in schema["fields"]}


def _proto_files(output_dir):
    return list((output_dir / "schemas").rglob("*.proto"))


class TestAvro:
    def test_each_item_and_value_type_is_a_null_first_union(self):
        # ``by_key`` comes first by name, so it defines the record.
        name = fqn(Gem)
        assert _avro_types(Stored) == {
            "by_key": {"type": "map", "values": ["null", GEM_RECORD]},
            "counts": {"type": "map", "values": ["null", "long"]},
            "gem_set": {"type": "array", "items": ["null", name]},
            "gems": {"type": "array", "items": ["null", name]},
            "nums": {"type": "array", "items": ["null", "long"]},
            "tags": {"type": "array", "items": ["null", "string"]},
        }

    def test_a_payload_with_none_items_round_trips(self):
        fastavro = pytest.importorskip("fastavro")
        domain = _domain(Stored)
        try:
            schema = generate_avro_schemas(domain.to_ir())[fqn(Stored)]
            with domain.domain_context():
                payload = Stored(
                    tags=["x", None],
                    nums={1, None},
                    gems=[Gem(name="a"), None],
                    gem_set={Gem(name="z"), None},
                    by_key={"a": Gem(name="b"), "c": None},
                    counts={"a": 1, "b": None},
                ).to_dict()
        finally:
            domain.close()
        payload.pop("_metadata")
        assert set(payload) == {"tags", "nums", "gems", "gem_set", "by_key", "counts"}
        for values in payload.values():
            items = values.values() if isinstance(values, dict) else values
            assert None in items

        parsed = fastavro.parse_schema(schema)
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, parsed, payload)
        buffer.seek(0)
        assert fastavro.schemaless_reader(buffer, parsed) == payload

    def test_a_collection_that_refuses_none_keeps_its_type(self):
        assert _avro_types(Sealed) == {
            "plain": {"type": "array", "items": "string"},
            "plain_by_key": {"type": "map", "values": GEM_RECORD},
            "plain_gems": {"type": "array", "items": fqn(Gem)},
        }

    @pytest.mark.parametrize(
        "changed",
        [
            {"plain": ["x", None]},
            {"plain_gems": [None]},
            {"plain_by_key": {"a": None}},
        ],
    )
    def test_a_collection_that_refuses_none_does_not_encode_it(self, changed):
        fastavro = pytest.importorskip("fastavro")
        schema = fastavro.parse_schema(generate_avro_schemas(_ir(Sealed))[fqn(Sealed)])
        payload = {"plain": ["x"], "plain_gems": [], "plain_by_key": {}}

        fastavro.schemaless_writer(io.BytesIO(), schema, payload)
        with pytest.raises(TypeError):
            fastavro.schemaless_writer(io.BytesIO(), schema, {**payload, **changed})

    def test_an_optional_collection_has_a_null_branch_at_both_levels(self):
        assert _avro_types(Noted) == {
            "aliased": {"type": "array", "items": ["null", "string"]},
            "notes": ["null", {"type": "array", "items": ["null", "string"]}],
        }

    def test_a_nullable_collection_inside_a_value_object(self):
        record = _avro_types(Mounted, Setting)["setting"]
        assert {field["name"]: field["type"] for field in record["fields"]} == {
            "marks": {"type": "array", "items": ["null", "string"]},
            "stones": {"type": "array", "items": ["null", GEM_RECORD]},
        }

    def test_an_untyped_collection_gets_no_null_branch(self):
        assert _avro_types(Loose) == {
            "anything": {"type": "array", "items": "string"},
            "mapping": {"type": "map", "values": "string"},
        }

    def test_a_written_file_keeps_the_union_around_a_fullname(self, tmp_path):
        write_schemas(_ir(Stored), tmp_path, fmt="avro")
        [path] = tmp_path.rglob("Stored.v1.avsc")
        fields = json.loads(path.read_text(encoding="utf-8"))["fields"]
        types = {field["name"]: field["type"] for field in fields}

        assert types["gems"]["items"] == ["null", fqn(Gem)]
        assert types["by_key"]["values"] == ["null", fqn(Gem)]


HOLDERS = pytest.mark.parametrize(
    "event_cls",
    [
        ListHeld,
        SetHeld,
        CountDictHeld,
        GemListHeld,
        GemSetHeld,
        GemDictHeld,
        AliasHeld,
    ],
)


def _assert_names_the_field(error, element_fqn, field_name):
    message = str(error)
    assert f"'{field_name}' of {element_fqn} " in message
    assert "Protobuf cannot carry a None item" in message


class TestProtobuf:
    @HOLDERS
    def test_write_schemas_raises(self, tmp_path, event_cls):
        with pytest.raises(ValueError) as exc:
            write_schemas(_ir(event_cls), tmp_path, fmt="protobuf")
        _assert_names_the_field(exc.value, fqn(event_cls), "held")

    @HOLDERS
    @pytest.mark.parametrize("fmt", ["protobuf", "all"])
    def test_the_command_raises(self, tmp_path, event_cls, fmt):
        ir_file = tmp_path / "ir.json"
        ir_file.write_text(json.dumps(_ir(event_cls)), encoding="utf-8")
        args = ["schema", "generate", f"--ir={ir_file}", f"--output={tmp_path}"]
        result = CliRunner().invoke(app, [*args, "--format", fmt])

        assert result.exit_code == 1
        assert isinstance(result.exception, ValueError)
        _assert_names_the_field(result.exception, fqn(event_cls), "held")
        assert _proto_files(tmp_path) == []

    def test_a_field_of_a_value_object_names_the_value_object(self, tmp_path):
        with pytest.raises(ValueError) as exc:
            write_schemas(_ir(Mounted, Setting), tmp_path, fmt="protobuf")
        _assert_names_the_field(exc.value, fqn(Setting), "marks")

    def test_a_nested_message_names_the_value_object_that_declares_the_field(self):
        """Value objects that refer to each other are nested messages in each file."""

        def value_object(name, **fields):
            return {
                "element_type": "VALUE_OBJECT",
                "name": name,
                "fqn": f"app.{name}",
                "fields": fields,
            }

        nullable = {
            "kind": "standard",
            "type": "List",
            "content_type": "String",
            "content_nullable": True,
        }
        node = {"kind": "value_object", "target": "app.Node"}
        edge = {"kind": "value_object", "target": "app.Edge"}
        index = {
            "app.Edge": value_object("Edge", node=node),
            "app.Node": value_object("Node", edge=edge, labels=nullable),
        }
        with pytest.raises(ValueError) as exc:
            generate_proto_schema(
                index["app.Edge"], all_elements=index, import_path=lambda _: None
            )
        _assert_names_the_field(exc.value, "app.Node", "labels")

    def test_the_whole_ir_function_raises(self):
        with (
            pytest.warns(RemovedInProtean021Warning),
            pytest.raises(ValueError) as exc,
        ):
            generate_proto_schemas(_ir(ListHeld))
        _assert_names_the_field(exc.value, fqn(ListHeld), "held")

    def test_a_failure_writes_no_proto_file(self, tmp_path):
        ir = _ir(Archived, ListHeld)
        assert fqn(Archived) < fqn(ListHeld)

        for write in (
            lambda: write_schemas(ir, tmp_path, fmt="protobuf"),
            lambda: write_all_schemas(ir, tmp_path),
        ):
            with pytest.raises(ValueError, match="cannot carry a None item"):
                write()
            assert _proto_files(tmp_path) == []

    def test_a_protobuf_failure_keeps_the_files_of_the_last_run(self, tmp_path):
        write_schemas(_ir(Archived), tmp_path, fmt="protobuf")
        kept = _proto_files(tmp_path)
        assert kept
        with pytest.raises(ValueError, match="cannot carry a None item"):
            write_schemas(_ir(Archived, ListHeld), tmp_path, fmt="protobuf")
        assert _proto_files(tmp_path) == kept

    def test_write_all_schemas_removes_the_proto_files_of_the_last_run(self, tmp_path):
        write_schemas(_ir(Archived), tmp_path, fmt="protobuf")
        assert _proto_files(tmp_path)
        with pytest.raises(ValueError, match="cannot carry a None item"):
            write_all_schemas(_ir(Archived, ListHeld), tmp_path)
        assert _proto_files(tmp_path) == []

    def test_write_all_schemas_keeps_the_other_formats_on_a_failure(self, tmp_path):
        with pytest.raises(ValueError, match="cannot carry a None item"):
            write_all_schemas(_ir(ListHeld), tmp_path)
        names = {path.name for path in tmp_path.rglob("ListHeld.*")}
        assert names == {"ListHeld.v1.json", "ListHeld.v1.avsc"}

    def test_a_name_clash_leaves_no_proto_file(self, tmp_path):
        """Two value objects named ``Address`` refer to each other, so one file defines both."""

        def cluster(module, other):
            return {
                "aggregate": {
                    "element_type": "AGGREGATE",
                    "name": f"{module.title()}Order",
                    "fqn": f"{module}.{module.title()}Order",
                    "fields": {},
                },
                "value_objects": {
                    f"{module}.Address": {
                        "element_type": "VALUE_OBJECT",
                        "name": "Address",
                        "fqn": f"{module}.Address",
                        "fields": {
                            "other": {
                                "kind": "value_object",
                                "target": f"{other}.Address",
                                "nullable": True,
                            }
                        },
                    }
                },
            }

        ir = {
            "ir_version": "0.5.0",
            "clusters": {
                "archive.ArchiveOrder": {
                    "aggregate": {
                        "element_type": "AGGREGATE",
                        "name": "ArchiveOrder",
                        "fqn": "archive.ArchiveOrder",
                        "fields": {},
                    }
                },
                "billing.BillingOrder": cluster("billing", "shipping"),
                "shipping.ShippingOrder": cluster("shipping", "billing"),
            },
            "projections": {},
        }
        with pytest.raises(ValueError, match="billing.Address and shipping.Address"):
            write_schemas(ir, tmp_path, fmt="protobuf")
        assert _proto_files(tmp_path) == []

    def test_a_collection_that_refuses_none_keeps_its_text(self, tmp_path):
        write_schemas(_ir(Sealed), tmp_path, fmt="protobuf")
        [path] = tmp_path.rglob("Sealed.v1.proto")
        gem = f".{fqn(Gem)}"
        assert path.read_text(encoding="utf-8") == (
            'syntax = "proto3";\n'
            f"package {__name__};\n"
            'import "Vault/value_objects/Gem.v1.proto";\n'
            "\n"
            "message Sealed {\n"
            "  repeated string plain = 1;\n"
            f"  map<string, {gem}> plain_by_key = 2;\n"
            f"  repeated {gem} plain_gems = 3;\n"
            "}\n"
        )

    def test_an_untyped_collection_does_not_raise(self, tmp_path):
        write_schemas(_ir(Loose), tmp_path, fmt="protobuf")
        [path] = tmp_path.rglob("Loose.v1.proto")
        text = path.read_text(encoding="utf-8")
        assert "  repeated string anything = 1;\n" in text
        assert "  map<string, string> mapping = 2;\n" in text

    @pytest.mark.parametrize(("fmt", "ext"), [("json", "json"), ("avro", "avsc")])
    def test_the_other_formats_still_write_the_element(self, tmp_path, fmt, ext):
        written = write_schemas(_ir(Stored), tmp_path, fmt=fmt)
        assert f"Stored.v1.{ext}" in {path.name for path in written}
