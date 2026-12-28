"""JSON Schema of a collection whose items or values accept ``None``."""

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

import jsonschema
import pytest

from protean import Aggregate, Event, ValueObject
from protean.domain import Domain
from protean.fields import List
from protean.ir.generators.schema import (
    DECIMAL_PATTERN,
    generate_element_schema,
    generate_schemas,
)
from protean.ir.generators.schema_writer import write_schemas
from protean.utils import fqn

pytestmark = pytest.mark.no_test_domain

type MaybeText = str | None
type MaybeTexts = list[str | None]


class Cut(Enum):
    ROUND = "round"
    OVAL = "oval"


class Gem(ValueObject):
    name: str


class Setting(ValueObject):
    stones: list[Gem | None]
    marks: list[str | None]
    sizes: set[int | None]
    by_slot: dict[str, Gem | None]


class Vault(Aggregate):
    name: str


class Stored(Event, part_of=Vault):
    tags: list[str | None]
    gems: list[Gem | None]
    by_key: dict[str, Gem | None]


class Sorted(Event, part_of=Vault):
    nums: set[int | None]
    gem_set: set[Gem | None]


class Sealed(Event, part_of=Vault):
    plain: list[str]
    plain_gems: list[Gem]
    plain_by_key: dict[str, Gem]


class Mounted(Event, part_of=Vault):
    setting: Setting


class Noted(Event, part_of=Vault):
    notes: list[str | None] | None = None
    aliased_items: list[MaybeText]
    aliased_list: MaybeTexts


class Typed(Event, part_of=Vault):
    dates: list[date | None]
    weights: list[Decimal | None]
    seals: list[bytes | None]
    cuts: list[Cut | None]


class Spare(Event, part_of=Vault):
    gems: list[Gem | None] | None = None
    gem_set: set[Gem | None] | None = None
    by_key: dict[str, Gem | None] | None = None


class Capped(Event, part_of=Vault):
    tags: List(content_type=str | None, max_length=2, required=True)


class Counted(Event, part_of=Vault):
    counts: dict[str, int | None]


class Labelled(Event, part_of=Vault):
    maybe: dict[str, str | None]
    strict: dict[str, str]


class Tracked(Event, part_of=Vault):
    ids: dict[str, uuid.UUID | None]
    prices: dict[str, Decimal | None]
    seals: dict[str, bytes | None]
    scans: dict[str, datetime | None]


NULL = {"type": "null"}
MAYBE_STRING = {"anyOf": [{"type": "string"}, NULL]}
MAYBE_GEM = {"anyOf": [{"$ref": f"#/$defs/{fqn(Gem)}"}, NULL]}


@pytest.fixture(scope="module")
def domain():
    domain = Domain(name="Nullable Items")
    try:
        for cls in (
            Gem,
            Setting,
            Vault,
            Stored,
            Sorted,
            Sealed,
            Mounted,
            Noted,
            Typed,
            Spare,
            Capped,
            Counted,
            Labelled,
            Tracked,
        ):
            domain.register(cls)
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


@pytest.fixture(scope="module")
def ir(domain):
    return domain.to_ir()


@pytest.fixture(scope="module")
def schemas(ir):
    return generate_schemas(ir)


def _error_paths(schema, payload):
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    return sorted(list(error.path) for error in validator.iter_errors(payload))


def _payload(domain, event_cls, **values):
    with domain.domain_context():
        payload = event_cls(**values).to_dict()
    payload.pop("_metadata")
    return payload


def test_list_items_and_value_object_dict_values_get_a_null_branch(schemas):
    properties = schemas[fqn(Stored)]["properties"]
    assert properties["tags"]["items"] == MAYBE_STRING
    assert properties["gems"]["items"] == MAYBE_GEM
    assert properties["by_key"]["additionalProperties"] == MAYBE_GEM


def test_an_event_payload_with_none_items_validates(domain, schemas):
    payload = _payload(
        domain,
        Stored,
        tags=["x", None],
        gems=[Gem(name="a"), None],
        by_key={"a": Gem(name="x"), "b": None},
    )
    assert payload == {
        "tags": ["x", None],
        "gems": [{"name": "a"}, None],
        "by_key": {"a": {"name": "x"}, "b": None},
    }
    assert _error_paths(schemas[fqn(Stored)], payload) == []


def test_set_items_get_a_null_branch_and_stay_unique(schemas):
    properties = schemas[fqn(Sorted)]["properties"]
    assert properties["nums"] == {
        "type": "array",
        "items": {"anyOf": [{"type": "integer"}, NULL]},
        "minItems": 1,
        "uniqueItems": True,
    }
    assert properties["gem_set"] == {
        "type": "array",
        "items": MAYBE_GEM,
        "minItems": 1,
        "uniqueItems": True,
    }


def test_a_collection_that_refuses_none_rejects_null(schemas):
    payload = {
        "plain": ["x", None],
        "plain_gems": [{"name": "a"}, None],
        "plain_by_key": {"a": {"name": "x"}, "b": None},
    }
    assert _error_paths(schemas[fqn(Sealed)], payload) == [
        ["plain", 1],
        ["plain_by_key", "b"],
        ["plain_gems", 1],
    ]


def test_a_nullable_item_of_another_type_is_rejected(schemas):
    payload = {"tags": [None, 1], "gems": [None, "a"], "by_key": {"a": 1, "b": None}}
    assert _error_paths(schemas[fqn(Stored)], payload) == [
        ["by_key", "a"],
        ["gems", 1],
        ["tags", 1],
    ]


def test_a_nullable_collection_inside_a_value_object(domain, schemas):
    schema = schemas[fqn(Mounted)]
    setting = schema["$defs"][fqn(Setting)]["properties"]
    assert setting["stones"]["items"] == MAYBE_GEM
    assert setting["marks"]["items"] == MAYBE_STRING
    assert setting["sizes"]["items"] == {"anyOf": [{"type": "integer"}, NULL]}
    assert setting["by_slot"]["additionalProperties"] == MAYBE_GEM

    payload = _payload(
        domain,
        Mounted,
        setting=Setting(
            stones=[None, Gem(name="a")],
            marks=[None],
            sizes={1, None},
            by_slot={"a": Gem(name="x"), "b": None},
        ),
    )
    assert _error_paths(schema, payload) == []


def test_a_written_file_keeps_the_null_branch_around_a_file_reference(ir, tmp_path):
    write_schemas(ir, tmp_path)
    [path] = tmp_path.rglob("Stored.v1.json")
    properties = json.loads(path.read_text(encoding="utf-8"))["properties"]

    expected = {"anyOf": [{"$ref": "../value_objects/Gem.v1.json"}, NULL]}
    assert properties["gems"]["items"] == expected
    assert properties["by_key"]["additionalProperties"] == expected


def test_an_optional_collection_has_a_null_branch_at_both_levels(schemas):
    notes = schemas[fqn(Noted)]["properties"]["notes"]
    assert notes["anyOf"] == [{"type": "array", "items": MAYBE_STRING}, NULL]


def test_an_optional_value_object_collection_has_a_null_branch_at_both_levels(schemas):
    properties = schemas[fqn(Spare)]["properties"]
    assert properties["gems"]["anyOf"] == [{"type": "array", "items": MAYBE_GEM}, NULL]
    assert properties["gem_set"]["anyOf"] == [
        {"type": "array", "items": MAYBE_GEM, "uniqueItems": True},
        NULL,
    ]
    assert properties["by_key"]["anyOf"] == [
        {"type": "object", "additionalProperties": MAYBE_GEM},
        NULL,
    ]


@pytest.mark.parametrize(
    ("name", "item"),
    [
        ("dates", {"type": "string", "format": "date"}),
        ("weights", {"type": "string", "pattern": DECIMAL_PATTERN}),
        ("seals", {"type": "string", "contentEncoding": "base64"}),
        ("cuts", {"type": "string"}),
    ],
)
def test_the_null_branch_keeps_the_item_schema_whole(schemas, name, item):
    items = schemas[fqn(Typed)]["properties"][name]["items"]
    assert items == {"anyOf": [item, NULL]}


def test_a_nullable_array_keeps_its_max_length(schemas):
    schema = schemas[fqn(Capped)]
    assert schema["properties"]["tags"]["items"] == MAYBE_STRING
    assert schema["properties"]["tags"]["maxItems"] == 2
    assert _error_paths(schema, {"tags": ["x", None]}) == []
    assert _error_paths(schema, {"tags": ["x", None, None]}) == [["tags"]]


@pytest.mark.parametrize("name", ["aliased_items", "aliased_list"])
def test_a_shared_type_that_accepts_none_gets_a_null_branch(schemas, name):
    assert schemas[fqn(Noted)]["properties"][name]["items"] == MAYBE_STRING


@pytest.mark.parametrize(
    ("ir_type", "expected"),
    [("List", {"type": "array"}), ("Dict", {"type": "object"})],
)
def test_a_nullable_item_with_no_json_form_writes_no_items(ir_type, expected):
    element = {
        "fields": {
            "blobs": {
                "kind": "standard",
                "type": ir_type,
                "content_type": "Mystery",
                "content_nullable": True,
                "required": True,
            }
        }
    }
    schema = generate_element_schema(element)
    assert schema["properties"]["blobs"] == expected


def test_a_scalar_dict_payload_with_a_none_value_validates(domain, schemas):
    payload = _payload(domain, Counted, counts={"a": 1, "b": None})
    assert payload == {"counts": {"a": 1, "b": None}}
    assert _error_paths(schemas[fqn(Counted)], payload) == []


def test_nullable_scalar_dict_values_get_a_null_branch(schemas):
    counts = schemas[fqn(Counted)]["properties"]["counts"]
    assert counts["additionalProperties"] == {"anyOf": [{"type": "integer"}, NULL]}

    labelled = schemas[fqn(Labelled)]["properties"]
    assert labelled["maybe"]["additionalProperties"] == MAYBE_STRING
    assert labelled["strict"]["additionalProperties"] == {"type": "string"}


@pytest.mark.parametrize(
    ("name", "value_schema"),
    [
        ("ids", {"type": "string", "format": "uuid"}),
        ("prices", {"type": "string", "pattern": DECIMAL_PATTERN}),
        ("seals", {"type": "string", "contentEncoding": "base64"}),
        ("scans", {"type": "string", "format": "date-time"}),
    ],
)
def test_a_nullable_dict_value_keeps_the_schema_of_its_type(
    schemas, name, value_schema
):
    tracked = schemas[fqn(Tracked)]["properties"]
    assert tracked[name]["additionalProperties"] == {"anyOf": [value_schema, NULL]}


def test_only_a_nullable_scalar_dict_accepts_a_null_value(domain, schemas):
    schema = schemas[fqn(Labelled)]
    payload = _payload(domain, Labelled, maybe={"a": None, "b": "x"}, strict={"a": "y"})
    assert payload == {"maybe": {"a": None, "b": "x"}, "strict": {"a": "y"}}
    assert _error_paths(schema, payload) == []

    payload["strict"] = {"a": None}
    assert _error_paths(schema, payload) == [["strict", "a"]]


def test_a_nullable_scalar_dict_rejects_a_value_of_another_type(schemas):
    assert _error_paths(schemas[fqn(Counted)], {"counts": {"a": "x", "b": None}}) == [
        ["counts", "a"]
    ]
