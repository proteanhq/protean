"""An ``auto`` field has the IR type of its value, in the IR, the generated schemas and ``ir diff``."""

from __future__ import annotations

import copy
import itertools
import json
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from protean import (
    Aggregate,
    Domain,
    Entity,
    Event,
    Index,
    Projection,
)
from protean.cli import app
from protean.cli.ir import EXIT_DIFF_NON_BREAKING
from protean.core.value_object import _value_object_from_entity
from protean.fields import FieldSpec, auto
from protean.ir import load_schema
from protean.ir.diff import classify_changes, diff_ir
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.schema import generate_schemas
from protean.ir.generators.schema_writer import write_schemas
from protean.ir.shared_types import resolve_shared_types
from protean.utils import fqn
from tests.ir.support import shared_types as shared

pytestmark = pytest.mark.no_test_domain

type LedgerId = int


class Customer(Aggregate):
    name: str | None = None


class Account(Aggregate):
    account_id: int = auto(identifier=True)
    seq: int = auto()
    name: str | None = None


class Ledger(Aggregate):
    ledger_id: LedgerId = auto(identifier=True)


class Ticket(Aggregate):
    ticket_id: str = auto(identifier=True)
    tracking: str = auto()


class Device(Aggregate):
    device_id: uuid.UUID = auto(identifier=True)
    label: str = auto()


class Parcel(Aggregate):
    parcel_id = FieldSpec(str, field_kind="auto", identifier=True)
    tracking_id = FieldSpec(str, field_kind="auto")


class Sensor(Aggregate):
    trace: uuid.UUID = auto()


class Invoice(Aggregate, indexes=[Index("reference")]):
    reference = FieldSpec(str, field_kind="auto")


class Receipt(Aggregate, indexes=[Index("receipt_id")]):
    receipt_id = FieldSpec(str, field_kind="auto", identifier=True)


class Address(Entity, part_of=Customer):
    city: str | None = None


class CustomerCounted(Event, part_of=Customer):
    number: int = auto()


class CustomerView(Projection):
    name: str | None = None


class CustomerCount(Projection):
    count_id: int = auto(identifier=True)


class Member(Aggregate, fact_events=True):
    name: str | None = None


class Badge(Aggregate, fact_events=True):
    id = FieldSpec(str, field_kind="auto", identifier=True)


class ScanReading(BaseModel):
    code: str | int | uuid.UUID


class ScanRecorded(Event, ScanReading, part_of=Customer):
    note: str | None = None


class CustomerJoined(Event, part_of=Customer, published=True):
    customer_ref = FieldSpec(str, field_kind="auto")


@contextmanager
def _domain(identity_type: str, *classes: type) -> Iterator[Domain]:
    """Yield a domain that holds ``classes``, with integer identities counted from 1."""
    config = {"identity_type": identity_type}
    identity_function = None
    if identity_type == "integer":
        config["identity_strategy"] = "function"
        identity_function = itertools.count(1).__next__
    domain = Domain(
        name="AutoTypes", config=config, identity_function=identity_function
    )
    try:
        for cls in classes:
            domain.register(cls)
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


def _ir(identity_type: str, *classes: type) -> dict:
    with _domain(identity_type, *classes) as domain:
        return domain.to_ir()


def _fields(ir: dict, cls: type) -> dict[str, Any]:
    return ir["clusters"][fqn(cls)]["aggregate"]["fields"]


def _json_types(ir: dict, cls: type) -> dict[str, Any]:
    return generate_schemas(ir)[fqn(cls)]["properties"]


def _avro_types(ir: dict, cls: type) -> dict[str, Any]:
    schema = generate_avro_schemas(ir)[fqn(cls)]
    return {field["name"]: field["type"] for field in schema["fields"]}


def _proto_lines(ir: dict, cls: type) -> dict[str, str]:
    """Return the type of each field in the message of ``cls``, by field name."""
    name = cls.__name__
    with tempfile.TemporaryDirectory() as output_dir:
        write_schemas(ir, output_dir, fmt="protobuf")
        (path,) = Path(output_dir).rglob(f"{name}.v1.proto")
        lines = path.read_text(encoding="utf-8").splitlines()
    declared = [line.strip().split(" = ")[0] for line in lines if line.endswith(";")]
    return {
        line.rpartition(" ")[2]: line.rpartition(" ")[0]
        for line in declared
        if line.count(" ") in (1, 2)
    }


@pytest.mark.parametrize(
    ("identity_type", "cls", "expected"),
    [
        ("integer", Customer, {"id": "Integer"}),
        ("string", Customer, {"id": "String"}),
        ("uuid", Customer, {"id": "UUID"}),
        ("integer", Account, {"account_id": "Integer", "seq": "Integer"}),
        ("string", Ticket, {"ticket_id": "String", "tracking": "String"}),
        ("uuid", Device, {"device_id": "UUID", "label": "String"}),
        ("uuid", Sensor, {"id": "UUID", "trace": "UUID"}),
        ("integer", Parcel, {"parcel_id": "String", "tracking_id": "String"}),
    ],
)
def test_the_ir_records_the_type_of_the_value(identity_type, cls, expected):
    ir = _ir(identity_type, cls)

    autos = {
        name: entry["type"]
        for name, entry in _fields(ir, cls).items()
        if entry["kind"] == "auto"
    }
    assert autos == expected
    assert '"Auto"' not in json.dumps(ir)
    jsonschema.validate(ir, load_schema())


def test_the_ir_schema_refuses_the_type_auto():
    ir = _ir("string", Customer)
    _fields(ir, Customer)["id"]["type"] = "Auto"

    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ir, load_schema())


class TestGeneratedSchemas:
    def test_an_added_integer_id_is_an_integer(self):
        ir = _ir("integer", Customer)

        assert _json_types(ir, Customer)["id"] == {"type": "integer"}
        assert _avro_types(ir, Customer)["id"] == "long"
        assert _proto_lines(ir, Customer)["id"] == "int64"

    def test_an_int_auto_field_is_an_integer(self):
        ir = _ir("integer", Account)

        properties = _json_types(ir, Account)
        assert properties["account_id"] == {"type": "integer"}
        assert properties["seq"] == {"type": "integer"}
        avro = _avro_types(ir, Account)
        assert avro["account_id"] == "long"
        assert avro["seq"] == "long"
        proto = _proto_lines(ir, Account)
        assert proto["account_id"] == "int64"
        assert proto["seq"] == "int64"

    @pytest.mark.parametrize(
        ("cls", "name", "json_type", "avro_type", "proto_type"),
        [
            (Address, "id", {"type": "integer"}, "long", "int64"),
            (CustomerView, "id", {"type": "integer"}, "long", "int64"),
            (CustomerCount, "count_id", {"type": "integer"}, "long", "int64"),
            (CustomerCounted, "number", {"type": "integer"}, "long", "int64"),
        ],
    )
    def test_an_element_other_than_an_aggregate_has_an_integer(
        self, cls, name, json_type, avro_type, proto_type
    ):
        ir = _ir(
            "integer", Customer, Address, CustomerCounted, CustomerView, CustomerCount
        )

        assert _json_types(ir, cls)[name] == json_type
        assert _avro_types(ir, cls)[name] == avro_type
        assert _proto_lines(ir, cls)[name] == proto_type
        jsonschema.validate(ir, load_schema())

    def test_a_uuid_auto_field_that_is_no_identifier(self):
        ir = _ir("uuid", Sensor)

        assert _json_types(ir, Sensor)["trace"] == {"format": "uuid", "type": "string"}
        assert _avro_types(ir, Sensor)["trace"] == {
            "logicalType": "uuid",
            "type": "string",
        }
        assert _proto_lines(ir, Sensor)["trace"] == "string"

    @pytest.mark.parametrize(
        ("identity_type", "json_type", "avro_type", "proto_type"),
        [
            ("integer", {"type": "integer"}, "long", "int64"),
            ("string", {"type": "string"}, "string", "string"),
            (
                "uuid",
                {"format": "uuid", "type": "string"},
                {"logicalType": "uuid", "type": "string"},
                "string",
            ),
        ],
    )
    def test_a_fact_event_types_its_copy_of_the_added_id(
        self, identity_type, json_type, avro_type, proto_type
    ):
        with _domain(identity_type, Member) as domain:
            ir = domain.to_ir()
            with domain.domain_context():
                member = Member(name="a")
                fact = Member._fact_event_cls(id=member.id, name=member.name)
                payload = fact.payload
        fact_cls = type(fact)

        assert _json_types(ir, fact_cls)["id"] == json_type
        assert _avro_types(ir, fact_cls)["id"] == avro_type
        assert _proto_lines(ir, fact_cls)["id"] == proto_type
        jsonschema.validate(payload, generate_schemas(ir)[fqn(fact_cls)])

    def test_a_value_object_built_from_an_entity_types_its_copy_of_the_added_id(self):
        copy_cls = _value_object_from_entity(Address)
        with _domain("integer", Customer, Address, copy_cls) as domain:
            ir = domain.to_ir()
            with domain.domain_context():
                address = Address(city="Pune")
                payload = copy_cls(id=address.id, city=address.city).to_dict()

        assert isinstance(payload["id"], int)
        assert _json_types(ir, copy_cls)["id"] == {
            "anyOf": [{"type": "integer"}, {"type": "null"}]
        }
        assert _avro_types(ir, copy_cls)["id"] == ["null", "long"]
        assert _proto_lines(ir, copy_cls)["id"] == "optional int64"
        jsonschema.validate(payload, generate_schemas(ir)[fqn(copy_cls)])

    def test_a_union_inherited_from_a_pydantic_model_ignores_the_identity_type(self):
        with _domain("integer", Customer, ScanRecorded) as domain:
            ir = domain.to_ir()
            with domain.domain_context():
                payload = ScanRecorded(code="scan-1").payload

        assert _json_types(ir, ScanRecorded)["code"] == {"type": "string"}
        jsonschema.validate(payload, generate_schemas(ir)[fqn(ScanRecorded)])

    @pytest.mark.parametrize("passed", [{"id": 7}, {"id": "42"}, {"id": -3}, {}])
    @pytest.mark.parametrize(
        "element", ["aggregate", "entity", "projection", "fact event", "entity copy"]
    )
    def test_the_json_schema_accepts_every_id_the_constructor_accepts(
        self, element, passed
    ):
        copy_cls = _value_object_from_entity(Address)
        elements = (Customer, Address, CustomerView, Member, copy_cls)
        with _domain("integer", *elements) as domain:
            cls = {
                "aggregate": Customer,
                "entity": Address,
                "projection": CustomerView,
                "fact event": Member._fact_event_cls,
                "entity copy": copy_cls,
            }[element]
            schema = generate_schemas(domain.to_ir())[fqn(cls)]
            with domain.domain_context():
                built = cls(**passed)
                payload = built.payload if element == "fact event" else built.to_dict()

        if passed or element != "entity copy":
            assert type(payload["id"]) is int
        jsonschema.validate(payload, schema)

    @pytest.mark.parametrize("cls", [Customer, Account])
    def test_the_json_schema_accepts_the_payload(self, cls):
        with _domain("integer", cls) as domain:
            schema = generate_schemas(domain.to_ir())[fqn(cls)]
            with domain.domain_context():
                payload = cls(name="a").to_dict()

        identity = payload[schema["x-protean-identity-field"]]
        assert isinstance(identity, int)
        jsonschema.validate(payload, schema)

    @pytest.mark.parametrize(
        ("identity_type", "cls", "name", "json_type", "avro_type"),
        [
            ("string", Customer, "id", {"maxLength": 36, "type": "string"}, "string"),
            (
                "string",
                Ticket,
                "ticket_id",
                {"maxLength": 36, "minLength": 1, "type": "string"},
                "string",
            ),
            (
                "uuid",
                Customer,
                "id",
                {"format": "uuid", "type": "string"},
                {"logicalType": "uuid", "type": "string"},
            ),
            (
                "uuid",
                Device,
                "device_id",
                {"format": "uuid", "type": "string"},
                {"logicalType": "uuid", "type": "string"},
            ),
        ],
    )
    def test_a_text_identity_is_a_string(
        self, identity_type, cls, name, json_type, avro_type
    ):
        ir = _ir(identity_type, cls)

        assert _json_types(ir, cls)[name] == json_type
        assert _avro_types(ir, cls)[name] == avro_type
        assert _proto_lines(ir, cls)[name] == "string"

    @pytest.mark.parametrize(
        ("identity_type", "cls", "name"),
        [("string", Ticket, "tracking"), ("uuid", Device, "label")],
    )
    def test_a_str_auto_field_is_a_string(self, identity_type, cls, name):
        ir = _ir(identity_type, cls)

        assert _json_types(ir, cls)[name] == {"minLength": 1, "type": "string"}
        assert _avro_types(ir, cls)[name] == "string"
        assert _proto_lines(ir, cls)[name] == "string"

    def test_a_legacy_auto_identifier_is_a_string_on_an_integer_domain(self):
        with _domain("integer", Parcel) as domain:
            ir = domain.to_ir()
            with domain.domain_context():
                payload = Parcel().to_dict()

        assert isinstance(payload["parcel_id"], str)
        assert _json_types(ir, Parcel)["parcel_id"] == {"type": "string"}
        assert _avro_types(ir, Parcel)["parcel_id"] == "string"
        assert _proto_lines(ir, Parcel)["parcel_id"] == "string"

    def test_an_older_ir_with_the_type_auto_gives_a_string(self):
        ir = _as_0_18(_ir("string", Customer), Customer, {"id": ADDED_ID})

        assert _json_types(ir, Customer)["id"] == {"type": "string"}
        assert _avro_types(ir, Customer)["id"] == "string"
        assert _proto_lines(ir, Customer)["id"] == "string"


class TestSharedTypes:
    def test_the_shared_type_supplies_the_type_of_an_auto_field(self):
        ir = _ir("integer", Ledger)

        assert _fields(ir, Ledger)["ledger_id"] == {
            "identifier": True,
            "kind": "auto",
            "shared_type": f"{__name__}.LedgerId",
        }
        resolved = _fields(resolve_shared_types(ir), Ledger)["ledger_id"]
        assert resolved["type"] == "Integer"
        assert _json_types(ir, Ledger)["ledger_id"] == {"type": "integer"}
        assert _avro_types(ir, Ledger)["ledger_id"] == "long"
        assert _proto_lines(ir, Ledger)["ledger_id"] == "int64"

    def test_a_changed_shared_type_is_reported_on_the_auto_field(self):
        left = shared.order_ir(shared.BareId, lambda: auto(identifier=True))
        right = copy.deepcopy(left)
        right["shared_types"][shared.fqn(shared.BareId)]["type"] = "Integer"

        report = classify_changes(diff_ir(left, right), left, right)

        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_type_changed", "value")
        ]


# The entries that Protean 0.18.0 wrote for these fields.
ADDED_ID = {
    "auto_generated": True,
    "identifier": True,
    "kind": "auto",
    "type": "Auto",
}
AUTO_IDENTIFIER = {"identifier": True, "kind": "auto", "type": "Auto"}
AUTO_FIELD = {"kind": "auto", "type": "Auto"}
INCREMENT_IDENTIFIER = {**AUTO_IDENTIFIER, "increment": True}
INCREMENT_FIELD = {**AUTO_FIELD, "increment": True}


def _as_0_18(ir: dict, cls: type, entries: dict[str, dict]) -> dict:
    """Return ``ir`` as 0.18 wrote it, with ``entries`` for the ``auto`` fields of ``cls``."""
    older = copy.deepcopy(ir)
    older["ir_version"] = "0.3.0"
    fields = _fields(older, cls)
    assert {n for n, f in fields.items() if f["kind"] == "auto"} == set(entries)
    fields.update(copy.deepcopy(entries))
    for entry in fields.values():
        entry.pop("nullable", None)
    return older


def _fact_event_fields(ir: dict, cls: type) -> dict[str, Any]:
    (event,) = ir["clusters"][fqn(cls)]["events"].values()
    assert event["is_fact_event"] is True
    return event["fields"]


def _changes(left: dict, right: dict) -> list[tuple[str, str | None]]:
    report = classify_changes(diff_ir(left, right), left, right)
    return [
        (change.change_type, change.field_name)
        for change in [*report.breaking_changes, *report.safe_changes]
    ]


class TestDiffWithAnOlderIR:
    @pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
    def test_the_unchanged_added_id_reports_nothing(self, identity_type):
        right = _ir(identity_type, Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})

        assert _changes(left, right) == []

    @pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
    def test_an_unchanged_auto_field_reports_nothing(self, identity_type):
        right = _ir(identity_type, Parcel)
        left = _as_0_18(
            right, Parcel, {"parcel_id": AUTO_IDENTIFIER, "tracking_id": AUTO_FIELD}
        )

        assert _changes(left, right) == []

    @pytest.mark.parametrize("identity_type", ["string", "integer"])
    def test_an_auto_identifier_that_becomes_an_integer_is_breaking(
        self, identity_type
    ):
        right = _ir(identity_type, Parcel)
        left = _as_0_18(
            right, Parcel, {"parcel_id": AUTO_IDENTIFIER, "tracking_id": AUTO_FIELD}
        )
        _fields(right, Parcel)["parcel_id"]["type"] = "Integer"

        assert _changes(left, right) == [("field_type_changed", "parcel_id")]

    def test_a_changed_identity_type_is_breaking_on_the_added_id(self):
        left = _as_0_18(_ir("string", Customer), Customer, {"id": ADDED_ID})
        right = _ir("integer", Customer)

        assert _changes(left, right) == [("field_type_changed", "id")]

    def test_another_length_on_the_identifier_is_breaking(self):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        _fields(right, Customer)["id"]["max_length"] = 20

        assert _changes(left, right) == [("field_check_tightened", "id")]

    def test_an_identifier_with_no_length_on_either_side_reports_nothing(self):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        del _fields(right, Customer)["id"]["max_length"]

        assert _changes(left, right) == []

    @pytest.mark.parametrize(
        ("setting", "value"),
        [("identity_strategy", "function"), ("identity_type", "integer")],
    )
    def test_a_length_of_36_is_breaking_when_the_old_value_was_no_uuid_text(
        self, setting, value
    ):
        right = _ir("string", Parcel)
        left = _as_0_18(
            right, Parcel, {"parcel_id": AUTO_IDENTIFIER, "tracking_id": AUTO_FIELD}
        )
        assert _fields(right, Parcel)["parcel_id"]["max_length"] == 36
        left["domain"][setting] = value

        assert _changes(left, right) == [("field_check_tightened", "parcel_id")]

    @pytest.mark.parametrize(
        ("older", "expected"),
        [
            (INCREMENT_IDENTIFIER, "field_check_tightened"),
            ({**AUTO_IDENTIFIER, "max_length": 20}, "field_check_loosened"),
            ({**AUTO_IDENTIFIER, "default": "x" * 40}, "field_check_tightened"),
            ({**AUTO_IDENTIFIER, "default": "<callable>"}, "field_check_tightened"),
        ],
    )
    def test_an_identifier_that_held_no_36_characters_reports_the_length(
        self, older, expected
    ):
        right = _ir("string", Parcel)
        left = _as_0_18(right, Parcel, {"parcel_id": older, "tracking_id": AUTO_FIELD})

        assert _changes(left, right) == [(expected, "parcel_id")]

    @pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
    def test_the_unchanged_copy_in_a_fact_event_reports_nothing(self, identity_type):
        right = _ir(identity_type, Member)
        left = _as_0_18(right, Member, {"id": ADDED_ID})
        _fact_event_fields(left, Member)["id"]["type"] = "String"

        assert _changes(left, right) == []

    def test_the_unchanged_copy_of_a_declared_identifier_reports_nothing(self):
        right = _ir("integer", Badge)
        left = _as_0_18(right, Badge, {"id": AUTO_IDENTIFIER})

        assert _changes(left, right) == []

    @pytest.mark.parametrize("renamed", [False, True])
    def test_an_old_reader_accepts_a_fact_event_without_the_added_id(self, renamed):
        right = _ir("string", Member)
        left = _as_0_18(right, Member, {"id": ADDED_ID})
        _fact_event_fields(left, Member)["id"]["type"] = "String"
        (fact_event,) = left["clusters"][fqn(Member)]["events"]
        old_id = generate_avro_schemas(left)[fact_event]["fields"][0]
        assert (old_id["name"], old_id["default"]) == ("id", None)
        fields = _fact_event_fields(right, Member)
        copied = fields.pop("id")
        if renamed:
            fields["member_id"] = {**copied, "renamed_from": ["id"]}

        report = classify_changes(diff_ir(left, right), left, right)

        (change,) = [*report.breaking_changes, *report.safe_changes]
        assert change.change_type == ("field_renamed" if renamed else "field_removed")
        assert change.forward_safe is True

    def test_a_fact_event_field_that_is_no_identifier_still_reports_none(self):
        right = _ir("string", Member)
        left = _as_0_18(right, Member, {"id": ADDED_ID})
        del _fact_event_fields(right, Member)["name"]["nullable"]

        assert _changes(left, right) == [("field_made_non_nullable", "name")]

    def test_a_changed_identity_type_is_breaking_on_the_fact_event(self):
        left = _as_0_18(_ir("string", Member), Member, {"id": ADDED_ID})
        right = _ir("integer", Member)

        assert _changes(left, right) == [("field_type_changed", "id")] * 2

    def test_a_declared_id_that_becomes_an_integer_is_breaking_on_the_fact_event(self):
        right = _ir("integer", Badge)
        left = _as_0_18(right, Badge, {"id": AUTO_IDENTIFIER})
        _fact_event_fields(right, Badge)["id"]["type"] = "Integer"

        assert _changes(left, right) == [("field_type_changed", "id")]

    def test_two_current_irs_compare_the_fact_event_as_recorded(self):
        right = _ir("integer", Member)
        left = copy.deepcopy(right)
        _fact_event_fields(left, Member)["id"]["type"] = "String"

        assert _changes(left, right) == [("field_type_changed", "id")]

    def test_an_older_ir_on_the_right_compares_the_recorded_type(self):
        left = _ir("string", Customer)
        right = _as_0_18(left, Customer, {"id": ADDED_ID})

        assert ("field_type_changed", "id") in _changes(left, right)

    def test_a_length_of_36_on_a_field_that_is_no_identifier_is_breaking(self):
        right = _ir("string", Parcel)
        left = _as_0_18(
            right, Parcel, {"parcel_id": AUTO_IDENTIFIER, "tracking_id": AUTO_FIELD}
        )
        _fields(right, Parcel)["tracking_id"]["max_length"] = 36

        assert _changes(left, right) == [("field_check_tightened", "tracking_id")]

    def test_an_older_identifier_type_still_reports_the_length(self):
        right = _ir("string", Parcel)
        identifier = {"identifier": True, "kind": "identifier", "type": "Identifier"}
        left = _as_0_18(
            right, Parcel, {"parcel_id": identifier, "tracking_id": AUTO_FIELD}
        )

        assert _changes(left, right) == [("field_check_tightened", "parcel_id")]

    def test_two_older_irs_compare_the_recorded_types(self):
        left = _as_0_18(_ir("string", Customer), Customer, {"id": ADDED_ID})
        right = copy.deepcopy(left)
        _fields(right, Customer)["id"]["type"] = "String"

        assert _changes(left, right) == [("field_type_changed", "id")]

    @pytest.mark.parametrize(
        ("new_type", "expected"),
        [("String", []), ("Integer", ["contract_field_type_changed"])],
    )
    def test_a_published_event_follows_the_same_rule(self, new_type, expected):
        right = _ir("string", Customer, CustomerJoined)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        (old_event,) = left["contracts"]["events"]
        (new_event,) = right["contracts"]["events"]
        old_event["fields"]["customer_ref"] = AUTO_FIELD
        new_event["fields"]["customer_ref"]["type"] = new_type

        breaks = diff_ir(left, right)["contracts"].get("breaking_changes", [])

        assert [change["type"] for change in breaks] == expected

    @pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
    def test_the_cli_reports_no_breaking_change(self, identity_type, tmp_path):
        right = _ir(identity_type, Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        paths = [tmp_path / "left.json", tmp_path / "right.json"]
        for path, ir in zip(paths, (left, right), strict=True):
            path.write_text(json.dumps(ir), encoding="utf-8")

        result = CliRunner().invoke(
            app, ["ir", "diff", "--left", str(paths[0]), "--right", str(paths[1])]
        )

        # The diff still lists the changed keys, and rates none as breaking.
        assert result.exit_code == EXIT_DIFF_NON_BREAKING, result.output

    @pytest.mark.parametrize(
        ("identity_type", "verdict"),
        [("string", "FORWARD"), ("integer", "NONE"), ("uuid", "FORWARD")],
    )
    def test_the_avro_verdict_compares_the_types_in_the_two_schemas(
        self, identity_type, verdict
    ):
        """The fact event's copy of the ``id`` loses the ``null`` branch it had in 0.18."""
        right = _ir(identity_type, Member)
        left = _as_0_18(right, Member, {"id": ADDED_ID})
        _fact_event_fields(left, Member)["id"]["type"] = "String"
        (fact_event,) = left["clusters"][fqn(Member)]["events"]

        report = classify_changes(diff_ir(left, right), left, right)

        assert not report.breaking_changes
        assert report.avro_verdict == verdict
        by_element = report.avro_verdicts_by_element()
        if identity_type == "integer":
            assert by_element == {fqn(Member): "NONE", fact_event: "NONE"}
        else:
            assert by_element == {fact_event: "FORWARD"}
            (change,) = report.avro_type_changes
            assert '["null", "string"]' in change.message

    def test_the_avro_verdict_of_a_projection_with_an_added_integer_id(self):
        right = _ir("integer", CustomerView)
        left = copy.deepcopy(right)
        left["ir_version"] = "0.3.0"
        projection = left["projections"][fqn(CustomerView)]["projection"]
        projection["fields"]["id"] = ADDED_ID

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdicts_by_element()[fqn(CustomerView)] == "NONE"

    def test_the_avro_verdict_of_a_renamed_integer_identifier(self):
        right = _ir("integer", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        fields = _fields(right, Customer)
        fields["customer_id"] = {**fields.pop("id"), "renamed_from": ["id"]}

        report = classify_changes(diff_ir(left, right), left, right)

        assert [c.change_type for c in report.safe_changes] == ["field_renamed"]
        assert report.avro_verdict == "NONE"

    def test_an_increment_identifier_that_becomes_text_changes_the_avro_type(self):
        right = _ir("string", Parcel)
        left = _as_0_18(
            right,
            Parcel,
            {"parcel_id": INCREMENT_IDENTIFIER, "tracking_id": AUTO_FIELD},
        )

        report = classify_changes(diff_ir(left, right), left, right)

        (change,) = report.avro_type_changes
        assert "'parcel_id' Avro type changed from 'long' to 'string'" in change.message

    def test_a_reported_type_change_is_not_listed_again_for_avro(self):
        right = _ir("string", Parcel)
        left = _as_0_18(
            right, Parcel, {"parcel_id": AUTO_IDENTIFIER, "tracking_id": AUTO_FIELD}
        )
        _fields(right, Parcel)["parcel_id"]["type"] = "Integer"

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdict == "NONE"
        assert report.avro_type_changes == []

    @pytest.mark.parametrize(
        ("older", "newer", "verdict"),
        [
            (INCREMENT_IDENTIFIER, {"identifier": True}, "FULL"),
            (INCREMENT_FIELD, {"nullable": True}, "FULL"),
            (INCREMENT_FIELD, {"required": True}, "FORWARD"),
            ({**INCREMENT_FIELD, "required": True}, {"nullable": True}, "BACKWARD"),
        ],
    )
    def test_an_increment_field_that_becomes_an_int_keeps_its_avro_type(
        self, older, newer, verdict
    ):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        _fields(left, Customer)["number"] = older
        _fields(right, Customer)["number"] = {
            "kind": "standard",
            "type": "Integer",
            **newer,
        }

        report = classify_changes(diff_ir(left, right), left, right)

        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            ("field_type_changed", "number")
        ]
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize(
        ("older", "new_type", "verdict"),
        [
            (INCREMENT_FIELD, "String", "FORWARD"),
            ({**INCREMENT_FIELD, "required": True}, "String", "NONE"),
            (INCREMENT_FIELD, "Integer", "FULL"),
        ],
    )
    def test_the_avro_verdict_of_a_renamed_increment_field(
        self, older, new_type, verdict
    ):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        _fields(left, Customer)["number"] = older
        _fields(right, Customer)["code"] = {
            "kind": "standard",
            "nullable": True,
            "renamed_from": ["number"],
            "type": new_type,
        }

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdict == verdict

    @pytest.mark.parametrize(
        ("content_type", "verdict"),
        [
            ("Integer", "NONE"),
            ("Date", "NONE"),
            ("DateTime", "FULL"),
            ("String", "FULL"),
            (None, "FULL"),
        ],
    )
    def test_the_avro_verdict_of_an_unchanged_dict_compares_the_map_values(
        self, content_type, verdict
    ):
        content = {"content_type": content_type} if content_type else {}
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"required": True, "type": "Dict", **content}
        _fields(left, Customer)["scores"] = {**entry, "kind": "dict"}
        _fields(right, Customer)["scores"] = {**entry, "kind": "standard"}

        report = classify_changes(diff_ir(left, right), left, right)

        assert not [*report.breaking_changes, *report.safe_changes]
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize("content_type", ["Date", "String"])
    def test_an_unchanged_list_of_another_type_keeps_its_avro_type(self, content_type):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"content_type": content_type, "required": True, "type": "List"}
        _fields(left, Customer)["days"] = {**entry, "kind": "list"}
        _fields(right, Customer)["days"] = {**entry, "kind": "standard"}

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdict == "FULL"

    def test_an_unchanged_date_keeps_its_avro_type(self):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"kind": "standard", "required": True, "type": "Date"}
        _fields(left, Customer)["born_on"] = entry
        _fields(right, Customer)["born_on"] = entry

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_type_changes == []
        assert report.avro_verdict == "FULL"

    def test_an_unchanged_datetime_changes_from_a_long_to_a_string(self):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"kind": "standard", "required": True, "type": "DateTime"}
        _fields(left, Customer)["joined_at"] = entry
        _fields(right, Customer)["joined_at"] = entry

        report = classify_changes(diff_ir(left, right), left, right)

        assert not [*report.breaking_changes, *report.safe_changes]
        (change,) = report.avro_type_changes
        assert change.field_name == "joined_at"
        assert "Avro type changed from 'long' to 'string'" in change.message
        assert report.avro_verdict == "NONE"

    @pytest.mark.parametrize("presence", [{"required": True}, {"nullable": True}])
    def test_an_unchanged_list_of_datetimes_changes_its_avro_items(self, presence):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"content_type": "DateTime", "type": "List", **presence}
        _fields(left, Customer)["visits"] = {**entry, "kind": "list"}
        _fields(right, Customer)["visits"] = {**entry, "kind": "standard"}

        report = classify_changes(diff_ir(left, right), left, right)

        assert not [*report.breaking_changes, *report.safe_changes]
        (change,) = report.avro_type_changes
        assert (
            'from \'{"type": "array", "items": "long"}\' '
            'to \'{"type": "array", "items": "string"}\''
        ) in change.message
        assert report.avro_verdict == "NONE"

    def test_a_datetime_that_becomes_a_string_changes_its_avro_type(self):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"kind": "standard", "required": True}
        _fields(left, Customer)["joined_at"] = {**entry, "type": "DateTime"}
        _fields(right, Customer)["joined_at"] = {**entry, "type": "String"}

        report = classify_changes(diff_ir(left, right), left, right)

        (change,) = report.breaking_changes
        assert (change.change_type, change.field_name) == (
            "field_type_changed",
            "joined_at",
        )
        assert report.avro_type_changes == []
        assert report.avro_verdict == "NONE"

    @pytest.mark.parametrize(
        ("older", "verdict"), [({}, "FORWARD"), ({"required": True}, "NONE")]
    )
    def test_the_avro_verdict_of_a_renamed_datetime(self, older, verdict):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"kind": "standard", "type": "DateTime"}
        _fields(left, Customer)["joined"] = {**entry, **older}
        _fields(right, Customer)["joined_at"] = {
            **entry,
            **(older or {"nullable": True}),
            "renamed_from": ["joined"],
        }

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdict == verdict

    def test_two_current_irs_keep_the_avro_type_of_a_datetime(self):
        left = _ir("string", Customer)
        _fields(left, Customer)["joined_at"] = {
            "kind": "standard",
            "required": True,
            "type": "DateTime",
        }
        right = copy.deepcopy(left)

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_type_changes == []
        assert report.avro_verdict == "FULL"

    @pytest.mark.parametrize(
        ("new_precision", "change_type"),
        [(12, "field_precision_widened"), (8, "field_type_changed")],
    )
    def test_a_changed_decimal_precision_is_rated_once(
        self, new_precision, change_type
    ):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"kind": "standard", "required": True, "scale": 2, "type": "Decimal"}
        _fields(left, Customer)["price"] = {**entry, "precision": 10}
        _fields(right, Customer)["price"] = {**entry, "precision": new_precision}

        report = classify_changes(diff_ir(left, right), left, right)

        (change,) = [*report.breaking_changes, *report.safe_changes]
        assert change.change_type == change_type
        assert report.avro_type_changes == []
        assert report.avro_verdict == "NONE"

    def test_an_upcaster_keeps_the_avro_type_change_backward_compatible(self):
        right = _ir("integer", Customer, CustomerCounted)
        event_fqn = fqn(CustomerCounted)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        old, new = (
            ir["clusters"][fqn(Customer)]["events"][event_fqn] for ir in (left, right)
        )
        old["fields"]["number"] = {
            "identifier": True,
            "kind": "identifier",
            "type": "Identifier",
        }
        new["fields"]["number"] = {
            "identifier": True,
            "kind": "standard",
            "type": "Integer",
        }
        new["__version__"] = 2
        new["__type__"] = old["__type__"].replace(".v1", ".v2")
        right["upcasters"] = {"CustomerCounted": [{"from_version": 1, "to_version": 2}]}

        report = classify_changes(diff_ir(left, right), left, right)

        assert report.avro_verdicts_by_element()[event_fqn] == "BACKWARD"

    @pytest.mark.parametrize("excluded", [False, True])
    def test_the_cli_prints_the_avro_type_change(self, excluded, tmp_path):
        right = _ir("integer", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        paths = [tmp_path / "left.json", tmp_path / "right.json"]
        for path, ir in zip(paths, (left, right), strict=True):
            path.write_text(json.dumps(ir), encoding="utf-8")
        if excluded:
            (tmp_path / "config.toml").write_text(
                f'[compatibility]\nexclude = ["{fqn(Customer)}"]\n', encoding="utf-8"
            )

        args = ["ir", "diff", "--left", str(paths[0]), "--right", str(paths[1])]
        result = CliRunner().invoke(app, [*args, "--dir", str(tmp_path)])

        assert result.exit_code == EXIT_DIFF_NON_BREAKING, result.output
        assert ("Avro compatibility: NONE" in result.output) is not excluded
        assert ("breaks BACKWARD: Field 'id'" in result.output) is not excluded

    @pytest.mark.parametrize("excluded", [False, True])
    def test_the_json_output_lists_the_avro_type_change(self, excluded, tmp_path):
        right = _ir("string", Customer)
        left = _as_0_18(right, Customer, {"id": ADDED_ID})
        entry = {"content_type": "Integer", "required": True, "type": "Dict"}
        _fields(left, Customer)["scores"] = {**entry, "kind": "dict"}
        _fields(right, Customer)["scores"] = {**entry, "kind": "standard"}
        paths = [tmp_path / "left.json", tmp_path / "right.json"]
        for path, ir in zip(paths, (left, right), strict=True):
            path.write_text(json.dumps(ir), encoding="utf-8")
        if excluded:
            (tmp_path / "config.toml").write_text(
                f'[compatibility]\nexclude = ["{fqn(Customer)}"]\n', encoding="utf-8"
            )

        args = ["ir", "diff", "--left", str(paths[0]), "--right", str(paths[1])]
        result = CliRunner().invoke(
            app, [*args, "--dir", str(tmp_path), "--format", "json"]
        )

        compatibility = json.loads(result.output)["compatibility"]
        assert compatibility["breaking_changes"] == []
        assert compatibility["safe_changes"] == []
        if excluded:
            assert compatibility["avro_verdict"] == "FULL"
            assert compatibility["avro_type_changes"] == []
            return
        assert compatibility["avro_verdict"] == "NONE"
        (change,) = compatibility["avro_type_changes"]
        assert change["element_fqn"] == fqn(Customer)
        assert change["field_name"] == "scores"
        assert (
            'from \'{"type": "map", "values": "string"}\' '
            'to \'{"type": "map", "values": "long"}\''
        ) in change["message"]


@pytest.mark.parametrize(
    ("identity_type", "cls", "name"),
    [("string", Invoice, "reference"), ("uuid", Receipt, "receipt_id")],
)
def test_an_indexed_auto_field_is_no_unbounded_string(identity_type, cls, name):
    ir = _ir(identity_type, cls)

    field = _fields(ir, cls)[name]
    assert field["type"] == "String"
    assert "max_length" not in field
    assert "UNBOUNDED_INDEXED_STRING" not in {d["code"] for d in ir["diagnostics"]}
