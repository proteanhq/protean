"""Written JSON Schema and Avro files refer to the file of each value object and entity.

A JSON Schema file holds a relative ``$ref`` to the referenced file. An Avro
file names the record by its fullname, and a reader loads the referenced file
first. In Avro, each file of a reference cycle nests every record of the cycle.
"""

from __future__ import annotations

import io
import json
import posixpath
import urllib.parse
from pathlib import Path
from typing import Any

import fastavro
import jsonschema
import pytest
from fastavro.schema import UnknownType, load_schema_ordered
from jsonschema.exceptions import best_match
from referencing import Registry, Resource

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.value_object import BaseValueObject
from protean.fields import Identifier, String, ValueObject
from protean.ir.generators.avro import generate_avro_schema, generate_avro_schemas
from protean.ir.generators.schema import (
    _build_flat_elements,
    generate_element_schema,
    generate_schemas,
)
from protean.ir.generators.schema_writer import write_all_schemas, write_schemas
from protean.utils import fqn

pytestmark = pytest.mark.no_test_domain


def _f(ir_type: str, **extra: Any) -> dict[str, Any]:
    return {"kind": "standard", "type": ir_type, **extra}


def _ref(kind: str, target: str, **extra: Any) -> dict[str, Any]:
    return {"kind": kind, "type": "VO", "target": target, **extra}


def _element(element_type: str, element_fqn: str, fields: dict[str, Any]) -> dict:
    return {
        "element_type": element_type,
        "name": element_fqn.rsplit(".", 1)[-1],
        "fqn": element_fqn,
        "fields": fields,
    }


ADDRESS = "shop.ordering.Address"
GEO = "shop.ordering.Geo"
MONEY = "shared.kernel.Money"
NODE = "shop.ordering.Node"
LINE = "shop.ordering.Line"
X = "shop.ordering.X"
Y = "shop.ordering.Y"
ORDER = "shop.ordering.Order"
ORDER_PLACED = "shop.ordering.OrderPlaced"
BADGE = "shop.reporting.Badge"
CARD = "shop.reporting.Card"
RING_A = "shop.ordering.RingA"
RING_B = "shop.ordering.RingB"
RING_C = "shop.ordering.RingC"
RING = [RING_A, RING_B, RING_C]

FILES = {
    ORDER: "Order/aggregates/Order.v1",
    ORDER_PLACED: "Order/events/OrderPlaced.v1",
    LINE: "Order/entities/Line.v1",
    X: "Order/entities/X.v1",
    Y: "Order/entities/Y.v1",
    ADDRESS: "Order/value_objects/Address.v1",
    GEO: "Order/value_objects/Geo.v1",
    MONEY: "Order/value_objects/Money.v1",
    NODE: "Order/value_objects/Node.v1",
    RING_A: "Order/value_objects/RingA.v1",
    RING_B: "Order/value_objects/RingB.v1",
    RING_C: "Order/value_objects/RingC.v1",
    BADGE: "value_objects/Badge.v1",
    CARD: "projections/Card.v1",
}


def _ir() -> dict[str, Any]:
    """Return an IR with every reference kind and the cycle cases.

    It holds a cross-module value object, a self-reference, an unplaced value
    object, a ``HasOne``/``HasMany`` cycle whose member holds a file-backed
    value object, and a cycle of three value objects.
    """
    order = _element(
        "AGGREGATE",
        ORDER,
        {
            "id": _f("Identifier", identifier=True),
            "addr": _ref("value_object", ADDRESS, required=True),
            "book": _ref("dict", ADDRESS),
            "lines": _ref("has_many", LINE),
            "node": _ref("value_object", NODE),
            # The aggregate holds two members of the RingA -> RingB -> RingC ring.
            "ring_a": _ref("value_object", RING_A),
            "ring_c": _ref("value_object", RING_C),
            "total": _ref("value_object", MONEY),
            # The aggregate holds both members of the X/Y cycle.
            "x": _ref("has_one", X),
            "y": _ref("has_one", Y),
        },
    )
    return {
        "clusters": {
            ORDER: {
                "aggregate": order,
                "entities": {
                    LINE: _element(
                        "ENTITY",
                        LINE,
                        {
                            "sku": _f("String", required=True),
                            "price": _ref("value_object", MONEY, required=True),
                        },
                    ),
                    X: _element(
                        "ENTITY",
                        X,
                        {
                            "home": _ref("value_object", ADDRESS),
                            "y": _ref("has_one", Y),
                        },
                    ),
                    Y: _element("ENTITY", Y, {"xs": _ref("has_many", X)}),
                },
                "value_objects": {
                    ADDRESS: _element(
                        "VALUE_OBJECT",
                        ADDRESS,
                        {
                            "city": _f("String", required=True),
                            "geo": _ref("value_object", GEO),
                        },
                    ),
                    GEO: _element(
                        "VALUE_OBJECT", GEO, {"lat": _f("Float", required=True)}
                    ),
                    MONEY: _element(
                        "VALUE_OBJECT", MONEY, {"amount": _f("Float", required=True)}
                    ),
                    NODE: _element(
                        "VALUE_OBJECT",
                        NODE,
                        {"label": _f("String"), "parent": _ref("value_object", NODE)},
                    ),
                    RING_A: _element(
                        "VALUE_OBJECT", RING_A, {"next": _ref("value_object", RING_B)}
                    ),
                    RING_B: _element(
                        "VALUE_OBJECT", RING_B, {"next": _ref("value_object", RING_C)}
                    ),
                    RING_C: _element(
                        "VALUE_OBJECT", RING_C, {"next": _ref("value_object", RING_A)}
                    ),
                },
                "events": {
                    ORDER_PLACED: _element(
                        "EVENT",
                        ORDER_PLACED,
                        {
                            "order_id": _f("Identifier", required=True),
                            "addr": _ref("value_object", ADDRESS, required=True),
                            "history": _ref("value_object_list", ADDRESS),
                        },
                    ),
                },
            }
        },
        "value_objects": {
            BADGE: _element("VALUE_OBJECT", BADGE, {"text": _f("String")}),
        },
        "projections": {
            CARD: {
                "projection": _element(
                    "PROJECTION",
                    CARD,
                    {
                        "id": _f("Identifier", identifier=True),
                        "badge": _ref("value_object", BADGE),
                    },
                )
            }
        },
    }


ADDRESS_PAYLOAD = {"city": "Pune", "geo": {"lat": 18.5}}
NODE_PAYLOAD = {"label": "a", "parent": {"label": "b", "parent": None}}
CYCLE_PAYLOAD = {"home": ADDRESS_PAYLOAD, "y": {"xs": [{"y": None}]}}
RING_PAYLOAD = {"next": {"next": {"next": None}}}

PAYLOADS = {
    ORDER: {
        "id": "o-1",
        "addr": ADDRESS_PAYLOAD,
        "book": {"home": ADDRESS_PAYLOAD},
        "lines": [{"sku": "S-1", "price": {"amount": 9.5}}],
        "node": NODE_PAYLOAD,
        "total": {"amount": 9.5},
        "ring_a": RING_PAYLOAD,
        "ring_c": RING_PAYLOAD,
        "x": CYCLE_PAYLOAD,
        "y": {"xs": [CYCLE_PAYLOAD]},
    },
    ORDER_PLACED: {
        "order_id": "o-1",
        "addr": ADDRESS_PAYLOAD,
        "history": [ADDRESS_PAYLOAD],
    },
    LINE: {"sku": "S-1", "price": {"amount": 1.0}},
    X: CYCLE_PAYLOAD,
    Y: {"xs": [CYCLE_PAYLOAD]},
    ADDRESS: ADDRESS_PAYLOAD,
    GEO: {"lat": 1.0},
    MONEY: {"amount": 1.0},
    NODE: NODE_PAYLOAD,
    RING_A: RING_PAYLOAD,
    RING_B: RING_PAYLOAD,
    RING_C: RING_PAYLOAD,
    BADGE: {"text": "gold"},
    CARD: {"id": "c-1", "badge": {"text": "gold"}},
}


@pytest.fixture
def schemas_dir(tmp_path: Path) -> Path:
    write_all_schemas(_ir(), tmp_path)
    return tmp_path / "schemas"


def _load(schemas_dir: Path, element_fqn: str, ext: str) -> Any:
    return json.loads((schemas_dir / f"{FILES[element_fqn]}.{ext}").read_text())


def _walk(node: Any):
    """Yield every dict inside a JSON value, depth first."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


# --- JSON Schema ---------------------------------------------------------------


class TestJsonFilesReferToFiles:
    def test_the_event_refers_to_the_value_object_file(self, schemas_dir):
        schema = _load(schemas_dir, ORDER_PLACED, "json")

        assert schema["properties"]["addr"] == {
            "$ref": "../value_objects/Address.v1.json"
        }
        assert schema["properties"]["history"] == {
            "anyOf": [
                {
                    "items": {"$ref": "../value_objects/Address.v1.json"},
                    "type": "array",
                },
                {"type": "null"},
            ]
        }
        assert "$defs" not in schema

    def test_each_reference_kind_points_to_its_file(self, schemas_dir):
        props = _load(schemas_dir, ORDER, "json")["properties"]

        assert props["addr"] == {"$ref": "../value_objects/Address.v1.json"}
        assert props["book"]["anyOf"][0] == {
            "additionalProperties": {"$ref": "../value_objects/Address.v1.json"},
            "type": "object",
        }
        assert props["lines"]["anyOf"][0] == {
            "items": {"$ref": "../entities/Line.v1.json"},
            "type": "array",
        }
        assert props["total"]["anyOf"][0] == {"$ref": "../value_objects/Money.v1.json"}

    def test_paths_cross_directories(self, schemas_dir):
        address = _load(schemas_dir, ADDRESS, "json")
        card = _load(schemas_dir, CARD, "json")

        assert address["properties"]["geo"]["anyOf"][0] == {"$ref": "Geo.v1.json"}
        assert card["properties"]["badge"]["anyOf"][0] == {
            "$ref": "../value_objects/Badge.v1.json"
        }

    def test_a_cycle_refers_to_the_other_file(self, schemas_dir):
        x = _load(schemas_dir, X, "json")
        y = _load(schemas_dir, Y, "json")

        assert x["properties"]["y"]["anyOf"][0] == {"$ref": "Y.v1.json"}
        assert x["properties"]["home"]["anyOf"][0] == {
            "$ref": "../value_objects/Address.v1.json"
        }
        assert y["properties"]["xs"]["anyOf"][0]["items"] == {"$ref": "X.v1.json"}
        assert "$defs" not in x
        assert "$defs" not in y

    def test_a_value_object_ring_refers_to_the_next_file(self, schemas_dir):
        for current, following in zip(RING, RING[1:] + RING[:1], strict=True):
            schema = _load(schemas_dir, current, "json")

            assert schema["properties"]["next"]["anyOf"][0] == {
                "$ref": f"{following.rsplit('.', 1)[-1]}.v1.json"
            }
            assert "$defs" not in schema

    def test_a_self_reference_points_to_its_own_file(self, schemas_dir):
        node = _load(schemas_dir, NODE, "json")

        assert node["properties"]["parent"]["anyOf"][0] == {"$ref": "Node.v1.json"}
        assert "$defs" not in node

    def test_every_file_ref_exists_and_no_file_backed_element_is_in_defs(
        self, schemas_dir
    ):
        files = sorted(schemas_dir.rglob("*.json"))
        assert len(files) == len(FILES)

        refs_seen = 0
        for path in files:
            schema = json.loads(path.read_text())
            assert not set(schema.get("$defs", {})) & set(FILES), path
            for node in _walk(schema):
                ref = node.get("$ref")
                if ref is None:
                    continue
                refs_seen += 1
                assert not ref.startswith("#"), (path, ref)
                assert (path.parent / ref).resolve().is_file(), (path, ref)
        assert refs_seen > 0


def _registry(schemas_dir: Path) -> Registry:
    return Registry().with_resources(
        (path.as_uri(), Resource.from_contents(json.loads(path.read_text())))
        for path in schemas_dir.rglob("*.json")
    )


def _validator(schemas_dir: Path, element_fqn: str, registry: Registry):
    uri = (schemas_dir / f"{FILES[element_fqn]}.json").as_uri()
    return jsonschema.Draft202012Validator({"$ref": uri}, registry=registry)


class TestJsonFilesValidateThroughARegistry:
    @pytest.mark.parametrize("element_fqn", sorted(FILES))
    def test_sample_payload_validates(self, schemas_dir, element_fqn):
        registry = _registry(schemas_dir)

        _validator(schemas_dir, element_fqn, registry).validate(PAYLOADS[element_fqn])

    def test_a_wrong_nested_value_is_rejected(self, schemas_dir):
        validator = _validator(schemas_dir, ORDER, _registry(schemas_dir))
        payload = {
            **PAYLOADS[ORDER],
            "lines": [{"sku": "S-1", "price": {"amount": "x"}}],
        }

        error = best_match(validator.iter_errors(payload))

        assert error.message == "'x' is not of type 'number'"
        assert list(error.absolute_path) == ["lines", 0, "price", "amount"]

    def test_a_wrong_value_two_files_away_is_rejected(self, schemas_dir):
        validator = _validator(schemas_dir, ORDER_PLACED, _registry(schemas_dir))
        payload = {
            **PAYLOADS[ORDER_PLACED],
            "addr": {"city": "Pune", "geo": {"lat": "n"}},
        }

        error = best_match(validator.iter_errors(payload))

        assert error.message == "'n' is not of type 'number'"
        assert list(error.absolute_path) == ["addr", "geo", "lat"]


# --- Avro --------------------------------------------------------------------


_AVRO_PRIMITIVES = {
    "null",
    "boolean",
    "int",
    "long",
    "float",
    "double",
    "bytes",
    "string",
}


def _defined_records(schema: Any) -> list[str]:
    """Return the fullnames of every record an Avro schema defines."""
    return [
        f"{node['namespace']}.{node['name']}"
        for node in _walk(schema)
        if node.get("type") == "record"
    ]


def _used_names(avro_type: Any) -> set[str]:
    """Return every type name an Avro type uses, defined or not."""
    if isinstance(avro_type, str):
        return set() if avro_type in _AVRO_PRIMITIVES else {avro_type}
    if isinstance(avro_type, list):
        return set().union(*(_used_names(branch) for branch in avro_type))
    kind = avro_type["type"]
    if kind == "record":
        return set().union(*(_used_names(f["type"]) for f in avro_type["fields"]))
    if kind == "array":
        return _used_names(avro_type["items"])
    if kind == "map":
        return _used_names(avro_type["values"])
    return _used_names(kind)


def _named_references(schema: Any) -> set[str]:
    """Return the type names a schema uses but does not define."""
    return _used_names(schema) - set(_defined_records(schema))


def _avro_files(schemas_dir: Path) -> dict[str, dict[str, Any]]:
    """Return each written ``.avsc`` schema, keyed by its main record's fullname."""
    files = {}
    for path in sorted(schemas_dir.rglob("*.avsc")):
        schema = json.loads(path.read_text())
        files[f"{schema['namespace']}.{schema['name']}"] = schema
    return files


def _parse_with_dependencies(
    name: str, files: dict[str, dict[str, Any]], named: dict[str, Any]
) -> Any:
    """Parse the files that ``name`` refers to, depth first, then ``name`` itself.

    A file whose record an earlier file already defined is skipped. That is
    the case for a member of a cycle, which the other member's file nests.
    """
    schema = files[name]
    for dependency in sorted(_named_references(schema)):
        if dependency not in named:
            _parse_with_dependencies(dependency, files, named)
    return fastavro.parse_schema(schema, named_schemas=named)


def _load_order(
    name: str, files: dict[str, dict[str, Any]], defined: set[str]
) -> list[str]:
    """Return the files to load for ``name``, each after the files it names.

    The order follows the guide: one file per cycle, because that file
    defines every record of the cycle.
    """
    order: list[str] = []
    schema = files[name]
    for dependency in sorted(_named_references(schema)):
        if dependency not in defined:
            order.extend(_load_order(dependency, files, defined))
    order.append(name)
    defined.update(_defined_records(schema))
    return order


class TestAvroFilesNameReferencedRecords:
    def test_the_event_names_the_value_object(self, schemas_dir):
        schema = _load(schemas_dir, ORDER_PLACED, "avsc")
        fields = {field["name"]: field["type"] for field in schema["fields"]}

        assert fields["addr"] == ADDRESS
        assert fields["history"] == ["null", {"type": "array", "items": ADDRESS}]
        assert _defined_records(schema) == [ORDER_PLACED]

    def test_a_cross_module_value_object_keeps_its_namespace(self, schemas_dir):
        line = _load(schemas_dir, LINE, "avsc")
        money = _load(schemas_dir, MONEY, "avsc")

        assert {f["name"]: f["type"] for f in line["fields"]}["price"] == MONEY
        assert (money["namespace"], money["name"]) == ("shared.kernel", "Money")

    def test_each_record_is_defined_only_in_its_own_file_outside_a_cycle(
        self, schemas_dir
    ):
        files = _avro_files(schemas_dir)
        assert set(files) == set(FILES)

        for name, schema in files.items():
            defined = set(_defined_records(schema))
            if name in (X, Y):
                assert defined == {X, Y}, name
            elif name in RING:
                assert defined == set(RING), name
            else:
                assert defined == {name}, name

    def test_the_aggregate_names_both_cycle_members(self, schemas_dir):
        order = _load(schemas_dir, ORDER, "avsc")

        assert _named_references(order) == {
            ADDRESS,
            LINE,
            MONEY,
            NODE,
            RING_A,
            RING_C,
            X,
            Y,
        }
        assert _defined_records(order) == [ORDER]

    def test_a_cycle_member_names_a_file_backed_value_object(self, schemas_dir):
        for member in (X, Y):
            schema = _load(schemas_dir, member, "avsc")

            assert _named_references(schema) == {ADDRESS}, member
            assert ADDRESS not in _defined_records(schema), member


def _sample(avro_type: Any, named: dict[str, Any], depth: int = 0) -> Any:
    """Build a sample value for an Avro type. Optional and repeated values stop at depth 3."""
    if isinstance(avro_type, list):
        branch = next(b for b in avro_type if b != "null")
        return _sample(branch, named, depth) if depth < 3 else None
    if isinstance(avro_type, str):
        if avro_type in named:
            return _sample(named[avro_type], named, depth)
        return {"string": "s", "long": 1, "double": 1.5, "boolean": True}[avro_type]
    kind = avro_type["type"]
    if kind == "record":
        return {
            field["name"]: _sample(field["type"], named, depth + 1)
            for field in avro_type["fields"]
        }
    if kind == "array":
        return [_sample(avro_type["items"], named, depth)] if depth < 3 else []
    if kind == "map":
        return {"k": _sample(avro_type["values"], named, depth)} if depth < 3 else {}
    return _sample(kind, named, depth)


class TestAvroFilesLoadAfterTheirReferences:
    @pytest.mark.parametrize("element_fqn", sorted(FILES))
    def test_sample_record_round_trips(self, schemas_dir, element_fqn):
        named: dict[str, Any] = {}
        parsed = _parse_with_dependencies(element_fqn, _avro_files(schemas_dir), named)
        record = _sample(element_fqn, named)
        assert record

        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, parsed, record)
        buffer.seek(0)

        assert fastavro.schemaless_reader(buffer, parsed, None) == record

    def test_the_aggregate_record_reaches_into_referenced_files(self, schemas_dir):
        named: dict[str, Any] = {}
        _parse_with_dependencies(ORDER, _avro_files(schemas_dir), named)
        record = _sample(ORDER, named)

        assert record["addr"] == {"city": "s", "geo": {"lat": 1.5}}
        assert record["lines"] == [{"price": {"amount": 1.5}, "sku": "s"}]

    def test_load_schema_ordered_loads_one_file_per_cycle(self, schemas_dir):
        order = _load_order(ORDER, _avro_files(schemas_dir), set())
        assert order[-1] == ORDER
        # Order names X, Y, RingA and RingC. One file of each cycle is loaded.
        assert len({X, Y} & set(order)) == 1
        assert len(set(RING) & set(order)) == 1

        parsed = load_schema_ordered(
            [str(schemas_dir / f"{FILES[name]}.avsc") for name in order]
        )
        named: dict[str, Any] = {}
        _parse_with_dependencies(ORDER, _avro_files(schemas_dir), named)
        record = _sample(ORDER, named)

        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, parsed, record)
        buffer.seek(0)
        assert fastavro.schemaless_reader(buffer, parsed, None) == record

    def test_a_referencing_file_alone_does_not_parse(self, schemas_dir):
        with pytest.raises(UnknownType, match=ADDRESS):
            fastavro.parse_schema(_load(schemas_dir, ORDER_PLACED, "avsc"))


# --- Writer and generators ---------------------------------------------------


def test_two_writes_give_identical_bytes(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    write_all_schemas(_ir(), first)
    write_all_schemas(_ir(), second)

    first_files = sorted(p.relative_to(first) for p in first.rglob("*"))
    assert any((first / relative).is_file() for relative in first_files)
    assert first_files == sorted(p.relative_to(second) for p in second.rglob("*"))
    for relative in first_files:
        if (first / relative).is_file():
            assert (first / relative).read_bytes() == (second / relative).read_bytes()


def test_write_schemas_writes_the_same_references_for_one_format(tmp_path):
    write_schemas(_ir(), tmp_path, fmt="json")
    schema = json.loads(
        (tmp_path / "schemas" / f"{FILES[ORDER_PLACED]}.json").read_text()
    )

    assert schema["properties"]["addr"] == {"$ref": "../value_objects/Address.v1.json"}


class TestInMemoryGeneratorsStaySelfContained:
    def test_generate_schemas_keeps_defs(self):
        schema = generate_schemas(_ir())[ORDER_PLACED]

        assert schema["properties"]["addr"] == {"$ref": f"#/$defs/{ADDRESS}"}
        assert set(schema["$defs"]) == {ADDRESS, GEO}

    def test_generate_avro_schemas_nests_records(self):
        schema = generate_avro_schemas(_ir())[ORDER_PLACED]

        assert _defined_records(schema) == [ORDER_PLACED, ADDRESS, GEO]
        assert not _named_references(schema)


class TestALookupThatMissesATarget:
    def test_json_keeps_the_missed_target_in_defs(self):
        flat = _build_flat_elements(_ir())
        schema = generate_element_schema(
            flat[LINE],
            all_elements=flat,
            ref_path={MONEY: "../value_objects/Money.v1.json"}.get,
        )
        order = generate_element_schema(
            flat[ORDER],
            all_elements=flat,
            ref_path={MONEY: "../value_objects/Money.v1.json"}.get,
        )

        assert schema["properties"]["price"] == {
            "$ref": "../value_objects/Money.v1.json"
        }
        assert "$defs" not in schema
        # Address has no file in this lookup, so it is in $defs, and its Geo
        # child is in $defs too. Money has a file and gets no entry.
        assert order["properties"]["addr"] == {"$ref": f"#/$defs/{ADDRESS}"}
        assert MONEY not in order["$defs"]
        assert {ADDRESS, GEO} <= set(order["$defs"])

    def test_json_inline_target_refers_to_its_file_backed_child(self):
        flat = _build_flat_elements(_ir())
        order = generate_element_schema(
            flat[ORDER],
            all_elements=flat,
            ref_path={GEO: "../value_objects/Geo.v1.json", MONEY: ""}.get,
        )

        address = order["$defs"][ADDRESS]
        assert address["properties"]["geo"]["anyOf"][0] == {
            "$ref": "../value_objects/Geo.v1.json"
        }
        assert GEO not in order["$defs"]
        # An empty string means "define it here", the same as None.
        assert order["properties"]["total"]["anyOf"][0] == {"$ref": f"#/$defs/{MONEY}"}
        assert MONEY in order["$defs"]

    def test_avro_nests_the_missed_target(self):
        flat = _build_flat_elements(_ir())
        schema = generate_avro_schema(
            flat[ORDER_PLACED],
            all_elements=flat,
            import_path={GEO: "Order/value_objects/Geo.v1.avsc", ADDRESS: ""}.get,
        )

        assert _defined_records(schema) == [ORDER_PLACED, ADDRESS]
        assert _named_references(schema) == {GEO}

    def test_avro_names_a_file_backed_target_by_its_fqn_without_all_elements(self):
        flat = _build_flat_elements(_ir())
        schema = generate_avro_schema(
            flat[ORDER_PLACED],
            import_path={ADDRESS: "Order/value_objects/Address.v1.avsc"}.get,
        )

        assert _named_references(schema) == {ADDRESS}


# --- Names a path or Avro reference must carry -------------------------------


def test_a_non_ascii_file_name_is_percent_encoded_and_resolves(tmp_path):
    street = "shop.ordering.Straße"
    ir = {
        "clusters": {
            ORDER: {
                "aggregate": _element(
                    "AGGREGATE",
                    ORDER,
                    {
                        "id": _f("Identifier", identifier=True),
                        "street": _ref("value_object", street, required=True),
                    },
                ),
                "value_objects": {
                    street: _element(
                        "VALUE_OBJECT", street, {"name": _f("String", required=True)}
                    )
                },
            }
        }
    }
    write_schemas(ir, tmp_path, fmt="json")
    schemas_dir = tmp_path / "schemas"
    order_path = schemas_dir / "Order/aggregates/Order.v1.json"
    order = json.loads(order_path.read_text())

    assert order["properties"]["street"] == {
        "$ref": "../value_objects/" + urllib.parse.quote("Straße") + ".v1.json"
    }
    validator = jsonschema.Draft202012Validator(
        {"$ref": order_path.as_uri()}, registry=_registry(schemas_dir)
    )
    validator.validate({"id": "o-1", "street": {"name": "Main"}})
    error = best_match(validator.iter_errors({"id": "o-1", "street": {}}))
    assert error.message == "'name' is a required property"


def test_an_avro_reference_uses_the_name_the_target_file_declares(tmp_path):
    ir = _ir()
    line = ir["clusters"][ORDER]["entities"][LINE]
    line["name"] = "LineItem"
    write_schemas(ir, tmp_path, fmt="avro")
    schemas_dir = tmp_path / "schemas"
    line_schema = json.loads(
        (schemas_dir / "Order/entities/LineItem.v1.avsc").read_text()
    )
    order = json.loads((schemas_dir / "Order/aggregates/Order.v1.avsc").read_text())
    lines_type = {f["name"]: f["type"] for f in order["fields"]}["lines"]

    assert line_schema["name"] == "LineItem"
    assert lines_type == [
        "null",
        {"type": "array", "items": "shop.ordering.LineItem"},
    ]
    named: dict[str, Any] = {}
    fastavro.parse_schema(_load(schemas_dir, MONEY, "avsc"), named_schemas=named)
    fastavro.parse_schema(line_schema, named_schemas=named)
    assert "shop.ordering.LineItem" in named


# --- A domain built from classes -----------------------------------------------


class Address(BaseValueObject):
    city = String()


class Order(BaseAggregate):
    addr = ValueObject(Address)


class OrderPlaced(BaseEvent):
    order_id = Identifier()
    addr = ValueObject(Address)


def test_a_domain_event_refers_to_the_value_object_file(tmp_path):
    domain = Domain(name="Repro", root_path=".")
    domain.register(Address)
    domain.register(Order)
    domain.register(OrderPlaced, part_of=Order)
    domain.init(traverse=False)
    with domain.domain_context():
        ir = domain.to_ir()
    domain.close()

    write_all_schemas(ir, tmp_path)
    events = tmp_path / "schemas" / "Order" / "events"
    schema = json.loads((events / "OrderPlaced.v1.json").read_text())
    avro = json.loads((events / "OrderPlaced.v1.avsc").read_text())
    address_avro = json.loads(
        (tmp_path / "schemas/Order/value_objects/Address.v1.avsc").read_text()
    )

    assert schema["properties"]["addr"]["anyOf"][0] == {
        "$ref": posixpath.join("..", "value_objects", "Address.v1.json")
    }
    assert "$defs" not in schema
    address_name = f"{address_avro['namespace']}.{address_avro['name']}"
    assert address_name == fqn(Address)
    assert {f["name"]: f["type"] for f in avro["fields"]}["addr"] == [
        "null",
        address_name,
    ]
