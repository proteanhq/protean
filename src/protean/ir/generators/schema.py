"""JSON Schema generator from IR field metadata.

Converts IR element dicts into standard JSON Schema (Draft 2020-12) dicts
with ``x-protean-*`` extension metadata.

Usage::

    from protean.ir.generators.schema import generate_element_schema, generate_schemas

    # Single element
    schema = generate_element_schema(element_ir)

    # All data-carrying elements in the IR
    schemas = generate_schemas(ir)

The output follows JSON Schema Draft 2020-12 conventions:

- ``$schema`` is set to ``https://json-schema.org/draft/2020-12/schema``
- Optional fields use ``anyOf: [{...}, {"type": "null"}]``
- Nested value objects and entities are placed in ``$defs`` with ``$ref``,
  keyed by the referenced element's fully qualified name (FQN)
- Deterministic output: all dict keys are sorted alphabetically
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

# ---------------------------------------------------------------------------
# IR type → JSON Schema type mapping
# ---------------------------------------------------------------------------

# A Decimal value travels in a JSON payload as str(Decimal), which switches
# to exponent notation (1E+2, 0E-8) for some values, so the pattern
# accepts an optional exponent.
DECIMAL_PATTERN = r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$"

_TYPE_MAP: dict[str, dict[str, Any]] = {
    "String": {"type": "string"},
    "Text": {"type": "string"},
    "Identifier": {"type": "string"},
    "Integer": {"type": "integer"},
    "Float": {"type": "number"},
    "Decimal": {"type": "string", "pattern": DECIMAL_PATTERN},
    "Boolean": {"type": "boolean"},
    "Date": {"type": "string", "format": "date"},
    "DateTime": {"type": "string", "format": "date-time"},
    "Status": {"type": "string"},
    "Auto": {"type": "string"},
}


# ---------------------------------------------------------------------------
# Field → JSON Schema property conversion
# ---------------------------------------------------------------------------


def _def_ref(target: str) -> str:
    """Return the ``$ref`` that points at ``target``'s ``$defs`` entry.

    The ``$defs`` key stays the raw FQN. The reference escapes it as a JSON
    Pointer token (RFC 6901) and then percent-encodes it for the URI
    fragment, so a hand-authored FQN with ``/``, ``~`` or ``%`` resolves.
    """
    token = target.replace("~", "~0").replace("/", "~1")
    return f"#/$defs/{quote(token, safe='~')}"


def _dict_schema(field: dict[str, Any]) -> dict[str, Any]:
    """Return the JSON Schema for a ``dict`` field.

    A dict whose values are a value object refers to it from
    ``additionalProperties``; any other dict is a plain object.
    """
    target = field.get("target")
    if not target:
        return {"type": "object"}
    return {
        "additionalProperties": {"$ref": _def_ref(target)},
        "type": "object",
    }


def _field_to_schema(field: dict[str, Any]) -> dict[str, Any]:
    """Convert a single IR field dict to a JSON Schema property dict.

    This is the core mapping function.  It handles every IR field kind
    (standard, text, identifier, status, auto, list, dict, value_object,
    value_object_list, has_one, has_many, reference) and applies
    constraints (maxLength, minLength, minimum, maximum, enum, etc.).
    """
    kind = field.get("kind", "standard")
    ir_type = field.get("type", "")

    if kind in _REF_KINDS:
        return _ref_schema(kind, field)

    if kind == "reference":
        return {"type": "string"}

    if kind == "list":
        return _list_schema(field)

    if kind == "dict":
        return _dict_schema(field)

    # Auto fields: integer when increment is set, string otherwise
    if kind == "auto" or ir_type == "Auto":
        if field.get("increment"):
            return {"type": "integer"}
        return {"type": "string"}

    # standard / text / identifier / status
    return _scalar_schema(field, ir_type)


#: Field kinds whose schema is a ``$ref`` to the target's ``$defs`` entry,
#: directly or as the items of an array.
_REF_KINDS = ("value_object", "has_one", "has_many", "value_object_list")


def _ref_schema(kind: str, field: dict[str, Any]) -> dict[str, Any]:
    """Return the JSON Schema for a field that refers to a ``$defs`` entry.

    A ``value_object`` or ``has_one`` field is the ``$ref`` itself; a
    ``has_many`` or ``value_object_list`` field is an array of it.
    """
    ref = {"$ref": _def_ref(field.get("target", ""))}
    if kind in ("value_object", "has_one"):
        return ref
    return {"items": ref, "type": "array"}


def _list_schema(field: dict[str, Any]) -> dict[str, Any]:
    """Return the JSON Schema for a ``list`` field, typed by its content type."""
    schema: dict[str, Any] = {"type": "array"}
    content_type = field.get("content_type")
    if content_type and content_type in _TYPE_MAP:
        schema["items"] = dict(sorted(_TYPE_MAP[content_type].items()))
    return dict(sorted(schema.items()))


def _scalar_schema(field: dict[str, Any], ir_type: str) -> dict[str, Any]:
    """Return the JSON Schema for a scalar field, with its constraints."""
    base = dict(_TYPE_MAP.get(ir_type, {"type": "string"}))

    # Constraints
    if field.get("max_length") is not None:
        base["maxLength"] = field["max_length"]
    if field.get("min_length") is not None:
        base["minLength"] = field["min_length"]
    _add_numeric_constraints(base, field, ir_type)
    if field.get("choices"):
        base["enum"] = field["choices"]

    return dict(sorted(base.items()))


def _add_numeric_constraints(
    base: dict[str, Any], field: dict[str, Any], ir_type: str
) -> None:
    """Add a field's bounds, or a Decimal's precision and scale, to ``base``."""
    if ir_type == "Decimal":
        # minimum/maximum only constrain numbers, and a Decimal is
        # published as a string, so its bounds are left out.
        if field.get("precision") is not None:
            base["x-precision"] = field["precision"]
        if field.get("scale") is not None:
            base["x-scale"] = field["scale"]
    else:
        if field.get("max_value") is not None:
            base["maximum"] = field["max_value"]
        if field.get("min_value") is not None:
            base["minimum"] = field["min_value"]


def _wrap_optional(schema: dict[str, Any]) -> dict[str, Any]:
    """Wrap a schema in ``anyOf`` with ``null`` for optional fields."""
    return {"anyOf": [schema, {"type": "null"}]}


# ---------------------------------------------------------------------------
# Element → JSON Schema conversion
# ---------------------------------------------------------------------------


def _collect_defs(
    fields: dict[str, dict[str, Any]],
    all_elements: dict[str, dict[str, Any]],
    _visited: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Recursively collect ``$defs`` for referenced value objects and entities.

    Walks the fields looking for ``value_object``, ``value_object_list``,
    ``has_one``, and ``has_many`` kinds, and ``dict`` fields whose values are
    a value object, then builds a schema for each referenced element and
    includes it in ``$defs`` under the element's FQN.

    A shared ``_visited`` set (keyed by target FQN) prevents infinite
    recursion on cyclic references and avoids expanding the same
    definition more than once.
    """
    if _visited is None:
        _visited = set()

    defs: dict[str, dict[str, Any]] = {}
    # A dict field only carries a ``target`` when its values are a value
    # object; an untyped dict has none and is skipped below.
    ref_kinds = ("value_object", "value_object_list", "has_one", "has_many", "dict")

    for field in fields.values():
        kind = field.get("kind")
        if kind not in ref_kinds:
            continue

        target_fqn = field.get("target", "")
        if not target_fqn or target_fqn in _visited:
            continue

        _visited.add(target_fqn)

        # Look up the referenced element in the flat index
        target_element = all_elements.get(target_fqn, {})
        target_fields = target_element.get("fields", {})

        if target_fields:
            nested_props, nested_required = _build_properties(target_fields)
            nested_schema: dict[str, Any] = {
                "properties": dict(sorted(nested_props.items())),
                "type": "object",
            }
            if nested_required:
                nested_schema["required"] = nested_required
            defs[target_fqn] = dict(sorted(nested_schema.items()))

            # Recurse into nested refs (shared visited set prevents cycles)
            nested_defs = _collect_defs(target_fields, all_elements, _visited)
            defs.update(nested_defs)
        else:
            # No fields found — emit a minimal object schema
            defs[target_fqn] = {"type": "object"}

    return defs


def _build_properties(
    fields: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """Build JSON Schema ``properties`` and ``required`` from IR fields.

    Returns:
        A tuple of (properties dict, sorted required list).
    """
    properties: dict[str, Any] = {}
    required: list[str] = []

    for fname, fspec in sorted(fields.items()):
        is_required = fspec.get("required") or fspec.get("identifier")
        if is_required:
            required.append(fname)
        properties[fname] = _property_schema(fspec, bool(is_required))

    return properties, sorted(required)


def _property_schema(fspec: dict[str, Any], is_required: bool) -> dict[str, Any]:
    """Build one field's property schema, with its description and default."""
    prop_schema = _field_to_schema(fspec)
    if not is_required:
        # Wrap all optional fields with anyOf null, including $ref
        prop_schema = _wrap_optional(prop_schema)

    if fspec.get("description"):
        prop_schema["description"] = fspec["description"]

    if "default" in fspec:
        default_val = fspec["default"]
        if default_val != "<callable>":
            if fspec.get("type") == "Decimal" and default_val is not None:
                # A Decimal is published as a string, so a numeric
                # default must be a string too to pass the field's schema.
                default_val = str(default_val)
            prop_schema["default"] = default_val

    return dict(sorted(prop_schema.items()))


def _build_extension_metadata(
    element: dict[str, Any],
) -> dict[str, Any]:
    """Build ``x-protean-*`` extension metadata from an IR element dict."""
    extensions: dict[str, Any] = {}

    element_type = element.get("element_type", "")
    if element_type:
        extensions["x-protean-element-type"] = element_type.lower()

    fqn = element.get("fqn", "")
    if fqn:
        extensions["x-protean-fqn"] = fqn

    # Aggregate linkage
    part_of = element.get("part_of")
    if part_of:
        extensions["x-protean-aggregate"] = part_of

    # Event-specific metadata
    if element.get("__version__") is not None:
        extensions["x-protean-version"] = element["__version__"]
    if element.get("__type__"):
        extensions["x-protean-type"] = element["__type__"]
    if element.get("published"):
        extensions["x-protean-published"] = True
    if element.get("is_fact_event"):
        extensions["x-protean-is-fact-event"] = True
    if element.get("auto_generated"):
        extensions["x-protean-auto-generated"] = True

    # Aggregate-specific metadata
    if element.get("identity_field"):
        extensions["x-protean-identity-field"] = element["identity_field"]

    options = element.get("options", {})
    if options.get("is_event_sourced"):
        extensions["x-protean-is-event-sourced"] = True

    # Index declarations (aggregates/entities)
    indexes = element.get("indexes")
    if indexes:
        extensions["x-protean-indexes"] = indexes

    return dict(sorted(extensions.items()))


# ---------------------------------------------------------------------------
# Flat element index builder
# ---------------------------------------------------------------------------


def _build_flat_elements(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build a flat FQN → element dict from the IR for ``$defs`` resolution.

    Scans clusters for aggregates, entities, value objects, commands, and
    events, the top-level ``value_objects`` section, and projections, so that
    ``_collect_defs`` can look up any referenced element.
    """
    elements: dict[str, dict[str, Any]] = {}

    for cluster in ir.get("clusters", {}).values():
        # Aggregate
        agg = cluster.get("aggregate", {})
        agg_fqn = agg.get("fqn", "")
        if agg_fqn:
            elements[agg_fqn] = agg

        # Entities
        elements.update(cluster.get("entities", {}))

        # Value objects
        elements.update(cluster.get("value_objects", {}))

        # Commands
        elements.update(cluster.get("commands", {}))

        # Events
        elements.update(cluster.get("events", {}))

    # Value objects that no cluster places
    elements.update(ir.get("value_objects", {}))

    # Projections (nested under a "projection" key)
    for proj_fqn, proj_wrapper in ir.get("projections", {}).items():
        proj = proj_wrapper.get("projection", proj_wrapper)
        elements[proj_fqn] = proj

    return elements


# ---------------------------------------------------------------------------
# Data-carrying element types
# ---------------------------------------------------------------------------

_DATA_ELEMENT_TYPES = frozenset(
    {"AGGREGATE", "ENTITY", "VALUE_OBJECT", "COMMAND", "EVENT", "PROJECTION"}
)


def iter_data_elements(
    flat: dict[str, dict[str, Any]],
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ``(fqn, element)`` for each data-carrying element with fields.

    Shared by every schema generator (JSON, Avro, Protobuf) and the schema
    writer: walks a flat FQN → element index in sorted order, skipping
    non-data element types and elements that carry no ``fields`` key.
    """
    for fqn, element in sorted(flat.items()):
        if element.get("element_type", "").upper() not in _DATA_ELEMENT_TYPES:
            continue
        if "fields" not in element:
            continue
        yield fqn, element


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_element_schema(
    element: dict[str, Any],
    *,
    all_elements: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a JSON Schema dict for a single IR element.

    Args:
        element: An IR element dict (aggregate, entity, value object,
            command, event, or projection) containing at minimum a
            ``fields`` key.
        all_elements: Optional flat FQN → element index used to resolve
            ``$defs`` for nested value objects and entities.  When
            ``None``, ``$defs`` for referenced elements will use a
            minimal ``{"type": "object"}`` placeholder.

    Returns:
        A JSON Schema Draft 2020-12 dict with ``x-protean-*`` extensions.
    """
    fields = element.get("fields", {})
    properties, required = _build_properties(fields)

    schema: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": dict(sorted(properties.items())),
        "type": "object",
    }

    if required:
        schema["required"] = required

    # Title from element name
    name = element.get("name", "")
    if name:
        schema["title"] = name

    # Description from element description
    description = element.get("description")
    if description:
        schema["description"] = description

    # $defs for nested references
    flat = all_elements or {}
    defs = _collect_defs(fields, flat)
    if defs:
        schema["$defs"] = dict(sorted(defs.items()))

    # x-protean-* extensions
    extensions = _build_extension_metadata(element)
    schema.update(extensions)

    return dict(sorted(schema.items()))


def generate_schemas(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Generate JSON Schema dicts for all data-carrying elements in the IR.

    Walks every cluster in the IR and generates a schema for each aggregate,
    entity, value object, command, and event.  Also processes projections.

    Args:
        ir: The full IR dict (from ``IRBuilder.build()``).

    Returns:
        A dict mapping FQN → JSON Schema dict, sorted by FQN.
    """
    flat = _build_flat_elements(ir)
    schemas = {
        fqn: generate_element_schema(element, all_elements=flat)
        for fqn, element in iter_data_elements(flat)
    }
    return dict(sorted(schemas.items()))
