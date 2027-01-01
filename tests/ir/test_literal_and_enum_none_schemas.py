"""JSON Schema and Avro output of a ``Literal`` that lists ``None`` and an Enum with a ``None`` value."""

import io
from enum import Enum
from typing import Any, Literal

import jsonschema
import pytest
from pydantic import BaseModel

from protean import Aggregate, Event
from protean.domain import Domain
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.schema import generate_schemas
from protean.utils import fqn

pytestmark = pytest.mark.no_test_domain


class Level(Enum):
    UNSET = None
    FIRST = 3


class PlainLevel(Enum):
    FIRST = 3


class AcceptsNone(BaseModel):
    literal: Literal[None, 3]  # noqa: PYI061 - the form under test
    enum: Level
    literals: list[Literal[None, 3]]  # noqa: PYI061 - the form under test
    enums: list[Level]
    literal_by_key: dict[str, Literal[None, 3]]  # noqa: PYI061 - the form under test
    enum_by_key: dict[str, Level]


class RefusesNone(BaseModel):
    literal: Literal[3]
    enum: PlainLevel
    literals: list[Literal[3]]
    enums: list[PlainLevel]
    literal_by_key: dict[str, Literal[3]]
    enum_by_key: dict[str, PlainLevel]


class Price(Aggregate):
    name: str


class Accepting(AcceptsNone, Event, part_of=Price):
    pass


class Refusing(RefusesNone, Event, part_of=Price):
    pass


NUMBERS: dict[str, Any] = {
    "literal": 3,
    "enum": 3,
    "literals": [3],
    "enums": [3],
    "literal_by_key": {"a": 3},
    "enum_by_key": {"a": 3},
}
NONES: dict[str, Any] = {
    "literal": None,
    "enum": None,
    "literals": [None, 3],
    "enums": [None, 3],
    "literal_by_key": {"a": None, "b": 3},
    "enum_by_key": {"a": None, "b": 3},
}


@pytest.fixture(scope="module")
def domain():
    domain = Domain(name="Listed None")
    try:
        for cls in (Price, Accepting, Refusing):
            domain.register(cls)
        domain.init(traverse=False)
        yield domain
    finally:
        domain.close()


@pytest.fixture(scope="module")
def ir(domain):
    return domain.to_ir()


def _payload(domain, event_cls, values):
    with domain.domain_context():
        payload = event_cls(**values).to_dict()
    payload.pop("_metadata")
    return payload


def _json_schema_accepts(ir, event_cls, payload):
    schema = generate_schemas(ir)[fqn(event_cls)]
    return jsonschema.Draft202012Validator(schema).is_valid(payload)


def _avro_round_trip(ir, event_cls, payload):
    fastavro = pytest.importorskip("fastavro")
    schema = fastavro.parse_schema(generate_avro_schemas(ir)[fqn(event_cls)])
    buffer = io.BytesIO()
    fastavro.schemaless_writer(buffer, schema, payload)
    buffer.seek(0)
    return fastavro.schemaless_reader(buffer, schema)


@pytest.mark.parametrize("values", [NUMBERS, NONES], ids=["numbers", "nones"])
def test_a_type_that_lists_none_accepts_its_payloads(domain, ir, values):
    payload = _payload(domain, Accepting, values)

    assert payload == values
    assert _json_schema_accepts(ir, Accepting, payload)
    assert _avro_round_trip(ir, Accepting, payload) == payload


@pytest.mark.parametrize("name", NONES)
def test_a_type_without_none_refuses_null(domain, ir, name):
    payload = _payload(domain, Refusing, NUMBERS)
    assert _json_schema_accepts(ir, Refusing, payload)
    assert _avro_round_trip(ir, Refusing, payload) == payload

    with_none = {**payload, name: NONES[name]}
    assert not _json_schema_accepts(ir, Refusing, with_none)
    with pytest.raises(TypeError):
        _avro_round_trip(ir, Refusing, with_none)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("literal", "3"),
        ("enum", "3"),
        ("literals", ["3"]),
        ("enums", ["3"]),
        ("literal_by_key", {"a": "3"}),
        ("enum_by_key", {"a": "3"}),
    ],
)
def test_a_none_first_integer_type_refuses_text(ir, name, text):
    with_text = {**NUMBERS, name: text}

    assert _json_schema_accepts(ir, Accepting, NUMBERS)
    assert not _json_schema_accepts(ir, Accepting, with_text)
    with pytest.raises((TypeError, ValueError)):
        _avro_round_trip(ir, Accepting, with_text)
