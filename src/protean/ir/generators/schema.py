"""JSON Schema (Draft 2020-12) generation from IR elements."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any
from urllib.parse import quote

from protean.ir.generators.base import carried_fields, has_null_branch
from protean.ir.schema_version import records_stored_form, with_nullable
from protean.ir.shared_types import resolve_shared_types

# A Decimal value travels in a JSON payload as str(Decimal), which switches
# to exponent notation (1E+2, 0E-8) for some values, so the pattern
# accepts an optional exponent.
DECIMAL_PATTERN = r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$"

_TYPE_MAP: dict[str, dict[str, Any]] = {
    "String": {"type": "string"},
    "Integer": {"type": "integer"},
    "Float": {"type": "number"},
    "Decimal": {"type": "string", "pattern": DECIMAL_PATTERN},
    "Boolean": {"type": "boolean"},
    "Date": {"type": "string", "format": "date"},
    "DateTime": {"type": "string", "format": "date-time"},
    "Time": {"type": "string"},
    "Duration": {"type": "string"},
    "UUID": {"type": "string", "format": "uuid"},
    "Bytes": {"type": "string", "contentEncoding": "base64"},
}


def _def_ref(target: str) -> str:
    """Return the ``$ref`` that points at ``target``'s ``$defs`` entry.

    The ``$defs`` key stays the raw FQN. The reference escapes it as a JSON
    Pointer token (RFC 6901) and then percent-encodes it for the URI
    fragment, so a hand-authored FQN with ``/``, ``~`` or ``%`` resolves.
    """
    token = target.replace("~", "~0").replace("/", "~1")
    return f"#/$defs/{quote(token, safe='~')}"


# A lookup from a target FQN to the ``$ref`` URI of the file that defines it.
# ``None`` or ``""`` means the target goes in ``$defs``.
RefPath = Callable[[str], str | None]


def _file_ref(target: str, ref_path: RefPath | None) -> str | None:
    """Return the file URI that ``ref_path`` gives ``target``, or ``None``."""
    if ref_path is None or not target:
        return None
    return ref_path(target) or None


def _target_ref(target: str, ref_path: RefPath | None) -> str:
    return _file_ref(target, ref_path) or _def_ref(target)


def _content_schema(field: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Return the schema of a collection field's item or value, with a ``null`` branch when its entry has ``content_nullable``."""
    return _wrap_optional(schema) if field.get("content_nullable") else schema


def _dict_schema(
    field: dict[str, Any], values: dict[str, Any] | None
) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object"}
    if values:
        schema["additionalProperties"] = _content_schema(field, values)
    _add_counts(schema, field, "maxProperties", "minProperties")
    return dict(sorted(schema.items()))


def _add_counts(
    schema: dict[str, Any], field: dict[str, Any], max_key: str, min_key: str
) -> None:
    """Write a collection field's ``max_length`` and ``min_length`` under the given keywords."""
    if field.get("max_length") is not None:
        schema[max_key] = field["max_length"]
    if field.get("min_length") is not None:
        schema[min_key] = field["min_length"]


def _field_to_schema(
    field: dict[str, Any], ref_path: RefPath | None = None
) -> dict[str, Any]:
    kind = field.get("kind", "standard")
    ir_type = field.get("type", "")

    if kind in _REF_KINDS:
        return _ref_schema(kind, field, ref_path)

    if kind == "reference":
        return {"type": "string"}

    if kind == "value_object_dict":
        return _dict_schema(field, {"$ref": _target_ref(field["target"], ref_path)})

    if ir_type in ("List", "Set"):
        return _array_schema(field, _field_item_schema(field))

    if ir_type == "Dict":
        return _dict_schema(field, _field_item_schema(field))

    return _scalar_schema(field, ir_type)


_REF_KINDS = (
    "value_object",
    "has_one",
    "has_many",
    "value_object_list",
    "value_object_set",
)


def _ref_schema(
    kind: str, field: dict[str, Any], ref_path: RefPath | None
) -> dict[str, Any]:
    ref = {"$ref": _target_ref(field.get("target", ""), ref_path)}
    if kind in ("value_object", "has_one"):
        return ref
    if kind == "has_many":
        return {"items": ref, "type": "array"}
    return _array_schema(field, ref)


def _item_schema(content_type: str | None) -> dict[str, Any] | None:
    """Return the schema of a List or Set item, or a Dict value, of ``content_type``, or ``None`` when Protean has none for that type."""
    if content_type not in _TYPE_MAP:
        return None
    return dict(sorted(_TYPE_MAP[content_type].items()))


def _field_item_schema(field: dict[str, Any]) -> dict[str, Any] | None:
    """Return the schema of a List or Set field's item, or a Dict field's value.

    An item of more than one type matches any of them. Returns ``None`` when
    Protean has no schema for one of its types.
    """
    if "content_types" not in field:
        return _item_schema(field.get("content_type"))
    schemas = [_item_schema(name) for name in field["content_types"]]
    return None if None in schemas else {"anyOf": schemas}


def _array_schema(
    field: dict[str, Any], items: dict[str, Any] | None
) -> dict[str, Any]:
    """Return the array schema of a list or set field whose items match ``items``."""
    schema: dict[str, Any] = {"type": "array"}
    if items:
        schema["items"] = _content_schema(field, items)
    if field.get("type") == "Set" or field.get("kind") == "value_object_set":
        schema["uniqueItems"] = True
    _add_counts(schema, field, "maxItems", "minItems")
    return dict(sorted(schema.items()))


def _scalar_schema(field: dict[str, Any], ir_type: str) -> dict[str, Any]:
    base = dict(_TYPE_MAP.get(ir_type, {"type": "string"}))

    if field.get("max_length") is not None:
        base["maxLength"] = field["max_length"]
    if field.get("min_length") is not None:
        base["minLength"] = field["min_length"]
    if field.get("pattern") is not None:
        # A JSON Schema ``pattern`` matches anywhere in the value, and the field
        # requires the whole value to match.
        base["pattern"] = f"^(?:{field['pattern']})$"
    _add_numeric_constraints(base, field, ir_type)
    if field.get("choices"):
        base["enum"] = field["choices"]

    return dict(sorted(base.items()))


def _add_numeric_constraints(
    base: dict[str, Any], field: dict[str, Any], ir_type: str
) -> None:
    """Add a field's bounds, or a Decimal's precision and scale, to ``base``."""
    if ir_type == "Decimal":
        # JSON Schema ``minimum``, ``maximum`` and their exclusive forms apply
        # only to numbers, and a Decimal is published as a string, so its bounds
        # are left out.
        if field.get("precision") is not None:
            base["x-precision"] = field["precision"]
        if field.get("scale") is not None:
            base["x-scale"] = field["scale"]
    else:
        if field.get("max_value") is not None:
            base["maximum"] = field["max_value"]
        if field.get("min_value") is not None:
            base["minimum"] = field["min_value"]
        if field.get("less_than") is not None:
            base["exclusiveMaximum"] = field["less_than"]
        if field.get("greater_than") is not None:
            base["exclusiveMinimum"] = field["greater_than"]


def _wrap_optional(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


# The field kinds whose schema refers to the definition of their ``target``.
_DEFINITION_KINDS = frozenset({*_REF_KINDS, "value_object_dict"})


def _references(
    fields: Mapping[str, Mapping[str, Any]],
) -> Iterator[Mapping[str, Any]]:
    """Yield each entry of ``fields`` whose schema refers to a definition."""
    for field in fields.values():
        if field.get("target") and field.get("kind") in _DEFINITION_KINDS:
            yield field


class _LocalTargets:
    """The targets that one schema defines itself, found one reference at a time.

    A carried target makes the schema define the registered target of the same name
    too, whichever comes first.
    """

    def __init__(self, file_of: Callable[[str], str | None] | None) -> None:
        self._file_of = file_of
        self._carried: set[str] = set()
        self._registered: set[str] = set()
        # The registered targets that only a file of their own defines so far.
        self._in_other_files: dict[str, dict[str, Any]] = {}

    def add(
        self, target: str, fields: dict[str, Any], is_carried: bool
    ) -> list[dict[str, Any]]:
        """Return each field map that the schema now defines because of this reference."""
        if is_carried:
            self._carried.add(target)
            registered = self._in_other_files.pop(target, None)
            return [fields] if registered is None else [fields, registered]
        if target in self._registered:
            return []
        self._registered.add(target)
        if target in self._carried or not (self._file_of and self._file_of(target)):
            return [fields]
        self._in_other_files[target] = fields
        return []


def _iter_targets(
    fields: Mapping[str, Mapping[str, Any]],
    all_elements: Mapping[str, dict[str, Any]],
    file_of: Callable[[str], str | None] | None,
) -> Iterator[tuple[str, dict[str, Any], bool]]:
    """Yield ``(target, target_fields, is_carried)`` for each reference in the schema of ``fields``.

    ``is_carried`` tells that the field entry itself holds the target's fields.
    The walk goes into each target that the same schema defines: a carried one,
    one that ``file_of`` gives no file, or a registered one that shares its name
    with a carried one. It goes into every carried target, because two of one name
    can hold different fields.
    """
    local = _LocalTargets(file_of)
    pending = [fields]
    while pending:
        for field in _references(pending.pop()):
            target = field["target"]
            carried = carried_fields(field)
            is_carried = carried is not None
            if carried is None:
                carried = all_elements.get(target, {}).get("fields", {})
            target_fields = dict(carried)
            yield target, target_fields, is_carried
            pending.extend(local.add(target, target_fields, is_carried))


def _without_carried_fields(
    fields: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return ``fields`` with the fields that each entry carries left out."""
    return {
        name: {key: value for key, value in entry.items() if key != "fields"}
        for name, entry in fields.items()
    }


def _with_carried_targets(
    element: Mapping[str, Any],
    all_elements: dict[str, dict[str, Any]] | None,
    file_of: Callable[[str], str | None] | None,
) -> tuple[dict[str, dict[str, Any]], Callable[[str], str | None] | None]:
    """Return the index and the file lookup to generate the schema of ``element`` with.

    The returned index also holds each target whose field entry carries its
    fields. The returned lookup gives such a target no file, so the schema of
    ``element`` defines it. Neither argument is changed.

    Raises:
        ValueError: The schema uses one name for two targets with different
            fields, and a field entry carries the fields of one of them.
    """
    flat = all_elements or {}
    fields = element.get("fields", {})
    own_fqn = element.get("fqn", "")
    definitions: dict[str, dict[str, Any]] = {own_fqn: fields} if own_fqn else {}
    carried: set[str] = set()
    clashing: set[str] = set()
    for target, target_fields, is_carried in _iter_targets(fields, flat, file_of):
        if is_carried:
            carried.add(target)
        elif target not in flat:
            # A value object that holds itself carries its fields on the outer entry only.
            continue
        # The walk compares the nested targets on their own. Of two entries for one
        # target in a cycle, each can end the cycle at another entry.
        first = definitions.setdefault(target, target_fields)
        if _without_carried_fields(first) != _without_carried_fields(target_fields):
            clashing.add(target)

    if clashes := sorted(carried & clashing):
        raise ValueError(
            f"The schema of {own_fqn or element.get('name', '')} uses the name "
            f"{', '.join(clashes)} for value objects with different fields, so one "
            f"would replace the other. Protean names a value object it builds from "
            f"an entity after that entity. Give two entities distinct names. Give two "
            f"copies of one entity distinct names with the `name` argument of "
            f"`value_object_from_entity`."
        )
    if not carried:
        return flat, file_of

    index = {
        **flat,
        **{fqn: {"fqn": fqn, "fields": definitions[fqn]} for fqn in carried},
    }
    if file_of is None:
        return index, None
    return index, lambda target: None if target in carried else file_of(target)


def _collect_defs(
    fields: dict[str, dict[str, Any]],
    all_elements: dict[str, dict[str, Any]],
    _visited: set[str] | None = None,
    ref_path: RefPath | None = None,
) -> dict[str, dict[str, Any]]:
    """Return the ``$defs`` of the elements that ``fields`` refer to, keyed by FQN.

    The result follows references transitively. ``_visited`` holds the target
    FQNs already expanded, so a cyclic reference ends and each definition is
    expanded once. A target with no fields gets ``{"type": "object"}``. A
    target that ``ref_path`` maps to a file gets no entry, and its own
    references stay in that file.
    """
    if _visited is None:
        _visited = set()

    defs: dict[str, dict[str, Any]] = {}

    for field in fields.values():
        if field.get("kind") not in _DEFINITION_KINDS:
            continue

        target_fqn = field.get("target", "")
        if not target_fqn or target_fqn in _visited:
            continue

        _visited.add(target_fqn)
        if _file_ref(target_fqn, ref_path):
            continue

        defs.update(_target_defs(target_fqn, all_elements, _visited, ref_path))

    return defs


def _target_defs(
    target_fqn: str,
    all_elements: dict[str, dict[str, Any]],
    _visited: set[str],
    ref_path: RefPath | None,
) -> dict[str, dict[str, Any]]:
    """Return the ``$defs`` entry of ``target_fqn`` and of the targets it refers to."""
    target_fields = all_elements.get(target_fqn, {}).get("fields", {})
    if not target_fields:
        return {target_fqn: {"type": "object"}}

    nested_props, nested_required = _build_properties(target_fields, ref_path)
    nested_schema: dict[str, Any] = {
        "properties": dict(sorted(nested_props.items())),
        "type": "object",
    }
    if nested_required:
        nested_schema["required"] = nested_required

    return {
        target_fqn: dict(sorted(nested_schema.items())),
        **_collect_defs(target_fields, all_elements, _visited, ref_path),
    }


def _build_properties(
    fields: dict[str, dict[str, Any]],
    ref_path: RefPath | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Return the JSON Schema ``properties`` and the sorted ``required`` list of IR fields."""
    properties: dict[str, Any] = {}
    required: list[str] = []

    for fname, fspec in sorted(fields.items()):
        if fspec.get("required") or fspec.get("identifier"):
            required.append(fname)
        properties[fname] = _property_schema(fspec, ref_path)

    return properties, sorted(required)


def _property_schema(
    fspec: dict[str, Any], ref_path: RefPath | None = None
) -> dict[str, Any]:
    """Return one field's property schema, with its description and default."""
    prop_schema = _field_to_schema(fspec, ref_path)
    if has_null_branch(fspec):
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
    """Return the ``x-protean-*`` extension metadata of an IR element."""
    extensions: dict[str, Any] = {}

    element_type = element.get("element_type", "")
    if element_type:
        extensions["x-protean-element-type"] = element_type.lower()

    fqn = element.get("fqn", "")
    if fqn:
        extensions["x-protean-fqn"] = fqn

    part_of = element.get("part_of")
    if part_of:
        extensions["x-protean-aggregate"] = part_of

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

    if element.get("identity_field"):
        extensions["x-protean-identity-field"] = element["identity_field"]

    options = element.get("options", {})
    if options.get("is_event_sourced"):
        extensions["x-protean-is-event-sourced"] = True

    indexes = element.get("indexes")
    if indexes:
        extensions["x-protean-indexes"] = indexes

    return dict(sorted(extensions.items()))


def _build_flat_elements(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return an index from FQN to element over the whole IR, for ``$defs`` lookup."""
    elements: dict[str, dict[str, Any]] = {}

    for cluster in ir.get("clusters", {}).values():
        agg = cluster.get("aggregate", {})
        agg_fqn = agg.get("fqn", "")
        if agg_fqn:
            elements[agg_fqn] = agg

        elements.update(cluster.get("entities", {}))

        elements.update(cluster.get("value_objects", {}))

        elements.update(cluster.get("commands", {}))

        elements.update(cluster.get("events", {}))

    # Value objects that no cluster places
    elements.update(ir.get("value_objects", {}))

    for proj_fqn, proj_wrapper in ir.get("projections", {}).items():
        proj = proj_wrapper.get("projection", proj_wrapper)
        elements[proj_fqn] = proj

    return elements


def _build_schema_elements(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the index of ``_build_flat_elements``, with ``nullable`` on an older IR's optional fields.

    An IR older than v0.5.0 does not record the key. ``ir`` comes from ``resolve_shared_types`` and is not changed.
    """
    flat = _build_flat_elements(ir)
    if records_stored_form(ir):
        return flat
    return {
        fqn: {
            **element,
            "fields": {
                name: with_nullable(field) for name, field in element["fields"].items()
            },
        }
        if "fields" in element
        else element
        for fqn, element in flat.items()
    }


_DATA_ELEMENT_TYPES = frozenset(
    {"AGGREGATE", "ENTITY", "VALUE_OBJECT", "COMMAND", "EVENT", "PROJECTION"}
)


def iter_data_elements(
    flat: Mapping[str, dict[str, Any]],
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ``(fqn, element)`` for each data-carrying element that has a ``fields`` key.

    The elements come from a flat index from FQN to element, in FQN order.
    """
    for fqn, element in sorted(flat.items()):
        if element.get("element_type", "").upper() not in _DATA_ELEMENT_TYPES:
            continue
        if "fields" not in element:
            continue
        yield fqn, element


def generate_element_schema(
    element: dict[str, Any],
    *,
    all_elements: dict[str, dict[str, Any]] | None = None,
    ref_path: RefPath | None = None,
) -> dict[str, Any]:
    """Return the JSON Schema (Draft 2020-12) of one IR element, with ``x-protean-*`` extensions.

    The schema of a ``nullable`` field, and of a ``reference`` field, is wrapped
    in ``anyOf`` with ``{"type": "null"}``. The element is read as IR v0.5.0, so
    a field with no ``nullable`` key refuses ``None`` unless it is a
    ``reference``. The ``items`` schema of a list or set whose item type is a
    union with ``None`` gets the same wrapper, and so does the
    ``additionalProperties`` schema of a ``Dict`` whose value type is a union
    with ``None``. An array has no ``items``, and an object has no
    ``additionalProperties``, when Protean has no JSON Schema for its item or
    value type. A referenced value object or entity goes in
    ``$defs`` under its fully qualified name
    (FQN). The field that refers to it holds a ``$ref`` to that entry. Every
    dict key in the output is sorted.

    Args:
        element: The IR of an aggregate, entity, value object, command, event
            or projection, with at least a ``fields`` key. Take it from an IR
            that ``resolve_shared_types`` returned, because a field with a
            shared type can leave out its type.
        all_elements: An index from FQN to element, used to build the
            ``$defs`` of referenced value objects and entities. Take these
            from the same resolved IR. Without it,
            each referenced element gets the placeholder
            ``{"type": "object"}``, unless the field entry carries the
            element's fields.
        ref_path: A lookup from a target FQN to the ``$ref`` URI of the file
            that defines it, such as ``"../value_objects/Address.v1.json"``.
            When the lookup returns a URI, the field refers to that file and
            the target gets no ``$defs`` entry. When it returns ``None`` or
            ``""``, or no lookup is given, the target goes in ``$defs``. A
            target whose fields the field entry carries always goes in
            ``$defs``.

    Raises:
        ValueError: Two value objects with one FQN and different fields would
            share a ``$defs`` entry.
    """
    flat, ref_path = _with_carried_targets(element, all_elements, ref_path)
    fields = element.get("fields", {})
    properties, required = _build_properties(fields, ref_path)

    schema: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": dict(sorted(properties.items())),
        "type": "object",
    }

    if required:
        schema["required"] = required

    name = element.get("name", "")
    if name:
        schema["title"] = name

    description = element.get("description")
    if description:
        schema["description"] = description

    defs = _collect_defs(fields, flat, ref_path=ref_path)
    if defs:
        schema["$defs"] = dict(sorted(defs.items()))

    extensions = _build_extension_metadata(element)
    schema.update(extensions)

    return dict(sorted(schema.items()))


def generate_schemas(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the JSON Schema of each data-carrying IR element, keyed and sorted by FQN.

    Args:
        ir: The full IR, as ``IRBuilder.build()`` returns it. In an IR older
            than v0.5.0, an optional field reads as one that accepts ``None``,
            unless it is a ``has_many`` field.

    Raises:
        ValueError: On the same name clash as :func:`generate_element_schema`,
            or as :func:`~protean.ir.shared_types.resolve_shared_types` raises.
    """
    flat = _build_schema_elements(resolve_shared_types(ir))
    schemas = {
        fqn: generate_element_schema(element, all_elements=flat)
        for fqn, element in iter_data_elements(flat)
    }
    return dict(sorted(schemas.items()))
