"""Generator for Apache Avro schema dicts (``.avsc`` content) from IR element dicts.

Conventions:

- Each element becomes an Avro ``record`` whose ``namespace`` is the element's
  module.
- A field that accepts ``None`` becomes a union with ``null``. A required one is
  ``["null", <type>]`` with no default, so data that lacks the field does not decode.
  Any other takes its static default as ``[<type>, "null"]``, or ``null`` as
  ``["null", <type>]``. Avro requires a union default to match the first branch.
- A field that refuses ``None`` takes its static default, or no default.
- A collection whose item or value type is a union with ``None`` writes that type as
  ``["null", <type>]``. Such a collection takes a static default only when every item
  in it is ``None``, or when it is empty.
- A ``String`` identity field maps to a plain ``string`` with no logical type,
  because an identifier can hold any string. Only a ``UUID`` field gets the
  ``uuid`` logical type.
- A nested value object or entity becomes a named record. The schema defines it
  once and refers to it by fullname (``namespace.Name``) after that, so a value
  object reused across namespaces still resolves. When the ``import_path`` lookup
  gives the target a file, the schema names it by fullname and does not define it.
  A target whose fields the field entry carries is always defined in the schema.
- Fields appear in sorted order, so the output is deterministic.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import Field, FiniteFloat, TypeAdapter

from protean.fields.spec import _parse_utc_datetime
from protean.ir.generators.base import (
    carried_fields,
    has_null_branch,
    module_path,
    short_name,
)
from protean.ir.generators.schema import (
    _build_schema_elements,
    _with_carried_targets,
    iter_data_elements,
)
from protean.ir.shared_types import resolve_shared_types
from protean.utils import _utc_datetime

# ``Integer`` maps to ``long`` (64-bit) because a Python int is unbounded and a
# 32-bit ``int`` would truncate it without an error. ``Float`` maps to ``double``
# for the same reason.

_TYPE_MAP: dict[str, Any] = {
    "String": "string",
    "Integer": "long",
    "Float": "double",
    "Decimal": "string",
    "Boolean": "boolean",
    "Date": {"type": "int", "logicalType": "date"},
    "DateTime": "string",
    "Time": "string",
    "Duration": "string",
    "UUID": {"type": "string", "logicalType": "uuid"},
    "Bytes": "string",
}


def _avro_namespace(element: dict[str, Any]) -> str:
    return module_path(element.get("fqn", "")) or "protean"


def _avro_name(element: dict[str, Any], fqn: str) -> str:
    return element.get("name", "") or short_name(fqn)


def _scalar_avro_type(field: Mapping[str, Any]) -> Any:
    """Return the Avro type of a scalar or auto IR field, without the ``null`` branch."""
    ir_type = field.get("type", "")
    # Avro's ``decimal`` logical type requires a positive precision no smaller
    # than the scale, so any other Decimal stays a string.
    if ir_type == "Decimal" and field.get("precision") is not None:
        precision, scale = field["precision"], field.get("scale", 0)
        if precision > 0 and 0 <= scale <= precision:
            return {
                "type": "bytes",
                "logicalType": "decimal",
                "precision": precision,
                "scale": scale,
            }
    return _TYPE_MAP.get(ir_type, "string")


# An index from FQN to IR element.
ElementIndex = Mapping[str, dict[str, Any]]

_NO_DEFAULT = object()


@dataclass(frozen=True)
class _Pending:
    """The state of one evaluation of nullable defaults. It holds each field by ``id``."""

    # The fields whose defaults are being encoded, outermost first.
    path: tuple[int, ...] = ()
    # Every field whose union order was needed so far, in order.
    needed: list[int] = dataclass_field(default_factory=list)
    # Each finished field's default, and the fields that its evaluation needed.
    finished: dict[int, tuple[Any, tuple[int, ...]]] = dataclass_field(
        default_factory=dict
    )

    def need(self, field_id: int) -> None:
        """Record that a default needs the union order of a field.

        Raises ``_RecursiveDefault`` when that field's own default is being encoded.
        """
        self.needed.append(field_id)
        if field_id in self.path:
            raise _RecursiveDefault(field_id)


class _RecursiveDefault(Exception):
    """Raised when the default of a field needs its own union order through another field."""

    def __init__(self, field_id: int) -> None:
        super().__init__()
        self.field_id = field_id


def _decimal_avro_default(default: Any, avro_type: Any) -> Any:
    """Encode a Decimal field's IR default for its Avro representation.

    Returns ``_NO_DEFAULT`` when the Avro type cannot hold the value, because
    an Avro default must match the field's type.
    """
    if avro_type == "string":
        return str(default)
    try:
        value = Decimal(str(default))
    except InvalidOperation:
        return _NO_DEFAULT
    if not value.is_finite():
        return _NO_DEFAULT
    # Integer arithmetic avoids the rounding of Decimal operations to the context
    # precision (28 digits by default), because an Avro decimal can be wider.
    sign, digits, exponent = value.as_tuple()
    coefficient = int("".join(map(str, digits)))
    shift = int(exponent) + avro_type["scale"]
    # Check the digit count before building a power of ten, because an
    # exponent such as 1E+1000000000 would otherwise allocate a huge integer.
    if coefficient == 0:
        unscaled_int = 0
    elif shift >= 0:
        if len(digits) + shift > avro_type["precision"]:
            return _NO_DEFAULT
        unscaled_int = coefficient * 10**shift
    else:
        if -shift > len(digits):
            return _NO_DEFAULT
        unscaled_int, remainder = divmod(coefficient, 10**-shift)
        if remainder:
            return _NO_DEFAULT
    if sign:
        unscaled_int = -unscaled_int
    if len(str(abs(unscaled_int))) > avro_type["precision"]:
        return _NO_DEFAULT
    # Avro stores a decimal as the two's-complement big-endian bytes of its
    # unscaled value, and a ``bytes`` default is a JSON string whose code
    # points 0-255 are those bytes.
    length = (unscaled_int + (unscaled_int < 0)).bit_length() // 8 + 1
    return unscaled_int.to_bytes(length, "big", signed=True).decode("latin-1")


_COLLECTION_TYPES = ("List", "Set", "Dict")

# The IR holds a default as the field declares it, such as ``"1"`` for an
# ``Integer``. Each adapter reads it as the field does, and refuses a value that
# the field's Avro type cannot hold.
_DEFAULT_ADAPTERS: dict[str, TypeAdapter[Any]] = {
    "Integer": TypeAdapter(Annotated[int, Field(ge=-(2**63), lt=2**63)]),
    "Float": TypeAdapter(FiniteFloat),
    "Boolean": TypeAdapter(bool),
    "Date": TypeAdapter(date),
    "DateTime": TypeAdapter(datetime),
}
_STRING_ADAPTER: TypeAdapter[Any] = TypeAdapter(str)


def _scalar_avro_default(ir_type: str, default: Any) -> Any:
    """Encode the IR default of a scalar field other than a Decimal for its Avro type.

    A Date becomes days since the epoch, and a DateTime becomes the UTC string that
    ``to_dict()`` writes. Returns ``_NO_DEFAULT`` when the value does not convert.
    """
    try:
        if ir_type == "DateTime":
            default = _parse_utc_datetime(default)
        value = _DEFAULT_ADAPTERS.get(ir_type, _STRING_ADAPTER).validate_python(default)
        if ir_type == "Date":
            return (value - date(1970, 1, 1)).days
        if ir_type == "DateTime":
            return _utc_datetime(value).isoformat()
    except ValueError:
        return _NO_DEFAULT
    return value


def _single_value_default(field: Mapping[str, Any], value: Any) -> Any:
    """Encode the default of a scalar or auto field, or of one item of a collection."""
    if value is None:
        return _NO_DEFAULT
    ir_type = field.get("type", "")
    if ir_type == "Decimal":
        return _decimal_avro_default(value, _scalar_avro_type(field))
    return _scalar_avro_default(ir_type, value)


def _record_target(
    holder: Mapping[str, Any], all_elements: ElementIndex
) -> Mapping[str, Any] | None:
    """Return the element that the field entry ``holder`` refers to, or ``None``.

    Fields that ``holder`` carries win over the index, because a registered value
    object can have the same FQN and other fields.
    """
    fields = carried_fields(holder)
    if fields is not None:
        return {"fqn": holder.get("target", ""), "fields": fields}
    return all_elements.get(holder.get("target", ""))


def _record_default(
    holder: Mapping[str, Any], value: Any, all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Encode a value object's IR form for the Avro record of ``holder``'s target.

    Returns ``_NO_DEFAULT`` when neither ``holder`` nor the index has the target's
    fields, or when the Avro type of one of its fields cannot hold that field's value.
    """
    target = _record_target(holder, all_elements)
    if target is None or not isinstance(value, Mapping):
        return _NO_DEFAULT
    record: dict[str, Any] = {}
    for name, field in target.get("fields", {}).items():
        # A field inside its own default is read with ``null`` last, the order that
        # the schema gives it when this default fits.
        inside_itself = pending.path[-1:] == (id(field),)
        null_first = (
            has_null_branch(field)
            and not inside_itself
            and _nullable_default(field, all_elements, pending) is _NO_DEFAULT
        )
        member = value.get(name)
        # A default inside a union must match its first branch.
        if not null_first:
            member = _encode_default(field, member, all_elements, pending)
        elif member is not None:
            member = _NO_DEFAULT
        if member is _NO_DEFAULT:
            return _NO_DEFAULT
        record[name] = member
    return record


def _item_default(
    field: Mapping[str, Any], item: Any, all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Encode one item of a collection field's default, or ``_NO_DEFAULT``."""
    if field.get("content_nullable"):
        # The item union has ``null`` first, and a default must match the first branch.
        return None if item is None else _NO_DEFAULT
    if "target" in field:
        return _record_default(field, item, all_elements, pending)
    return _single_value_default({"type": field.get("content_type", "")}, item)


def _map_default(
    field: Mapping[str, Any], value: Any, all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Encode a dict field's default for its Avro ``map``, or ``_NO_DEFAULT``."""
    if not isinstance(value, Mapping) or not all(isinstance(k, str) for k in value):
        return _NO_DEFAULT
    encoded = {
        k: _item_default(field, item, all_elements, pending)
        for k, item in value.items()
    }
    return _NO_DEFAULT if _NO_DEFAULT in encoded.values() else encoded


def _array_default(
    field: Mapping[str, Any], value: Any, all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Encode a list or set field's default for its Avro ``array``, or ``_NO_DEFAULT``."""
    if not isinstance(value, list):
        return _NO_DEFAULT
    items = [_item_default(field, item, all_elements, pending) for item in value]
    return _NO_DEFAULT if _NO_DEFAULT in items else items


def _encode_default(
    field: Mapping[str, Any], value: Any, all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Encode ``value`` for the Avro type of an IR field, without the ``null`` branch.

    Returns ``_NO_DEFAULT`` when that type cannot hold the value.
    """
    kind, ir_type = field.get("kind", "standard"), field.get("type", "")
    if kind in ("value_object", "has_one"):
        return _item_default(field, value, all_elements, pending)
    if kind == "value_object_dict" or ir_type == "Dict":
        return _map_default(field, value, all_elements, pending)
    if (
        kind in ("value_object_list", "value_object_set", "has_many")
        or ir_type in _COLLECTION_TYPES
    ):
        return _array_default(field, value, all_elements, pending)
    return _single_value_default(field, value)


def _static_default(
    field: Mapping[str, Any], all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Return an IR field's default encoded for its Avro type, or ``_NO_DEFAULT``.

    A ``None`` default and a callable default count as none.
    """
    default = field.get("default")
    if default is None or default == "<callable>":
        return _NO_DEFAULT
    if field.get("type") == "String" and type(default) is int:
        # An ``Identifier`` field reads a number as its text.
        default = str(default)
    return _encode_default(field, default, all_elements, pending)


def _is_required(field: Mapping[str, Any]) -> bool:
    return bool(field.get("required") or field.get("identifier"))


def _nullable_default(
    field: Mapping[str, Any], all_elements: ElementIndex, pending: _Pending
) -> Any:
    """Return the encoded default of a field with a ``null`` branch, or ``_NO_DEFAULT``.

    ``_NO_DEFAULT`` means that ``null`` is the first branch. A required field has no
    default, because a reader would use it to fill a field that the data lacks.
    When the defaults of two or more fields need each other's union order, each of
    those defaults counts as none.
    """
    if _is_required(field):
        return _NO_DEFAULT
    field_id = id(field)
    if field_id in pending.finished:
        default, needed = pending.finished[field_id]
        # A field that this default needed can be pending here, and a new evaluation
        # would then raise. The replay raises for the same field.
        for needed_id in needed:
            pending.need(needed_id)
        return default
    start = len(pending.needed)
    pending.need(field_id)
    try:
        default = _static_default(
            field, all_elements, replace(pending, path=(*pending.path, field_id))
        )
    except _RecursiveDefault as cycle:
        # Fields between here and the repeated one were encoded on an order that
        # is not settled, so only the repeated field's own frame can stop.
        if cycle.field_id != field_id:
            raise
        default = _NO_DEFAULT
    pending.finished[field_id] = default, tuple(dict.fromkeys(pending.needed[start:]))
    return default


def _type_and_default(
    field: Mapping[str, Any], avro_type: Any, all_elements: ElementIndex
) -> tuple[Any, Any]:
    """Return a field's Avro type with any ``null`` branch, and its default or ``_NO_DEFAULT``."""
    if not has_null_branch(field):
        return avro_type, _static_default(field, all_elements, _Pending())
    default = _nullable_default(field, all_elements, _Pending())
    if default is not _NO_DEFAULT:
        return [avro_type, "null"], default
    return ["null", avro_type], _NO_DEFAULT if _is_required(field) else None


def has_emittable_default(
    field: Mapping[str, Any], all_elements: ElementIndex | None = None
) -> bool:
    """Return whether the Avro schema writes a default for ``field``, ``null`` included.

    A field that accepts ``None`` gets one unless it is required. A field that
    refuses ``None`` gets one when its IR default is static and fits its Avro type.
    A collection or value object default fits when each value inside it fits the
    Avro type of its own item or field. When that type is a union with ``null``,
    the value must fit the first branch.

    ``all_elements`` is the index that ``generate_avro_schema`` takes. A value
    object default counts only when the index or the field entry holds the value
    object's fields.

    The compatibility classifier calls this function. Its verdict then matches the
    schema this module generates.
    """
    _, default = _type_and_default(field, "value", all_elements or {})
    return default is not _NO_DEFAULT


ImportPath = Callable[[str], str | None]


def _content_type(field: Mapping[str, Any], avro_type: Any) -> Any:
    """Return the Avro type of a collection's item or value, with any ``null`` branch."""
    return ["null", avro_type] if field.get("content_nullable") else avro_type


def _field_to_avro_type(
    field: dict[str, Any],
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
    import_path: ImportPath | None = None,
) -> Any:
    """Return the Avro type of an IR field, without the ``null`` branch.

    ``defined`` holds the record names this schema has already emitted. A repeated
    value object or entity reference is emitted by name, because Avro rejects a
    duplicate record definition.
    """
    kind = field.get("kind", "standard")

    if kind in ("value_object", "has_one"):
        return _named_record(field, all_elements, defined, import_path)

    if kind in ("value_object_list", "value_object_set", "has_many"):
        return {
            "type": "array",
            "items": _content_type(
                field, _named_record(field, all_elements, defined, import_path)
            ),
        }

    if kind == "reference":
        return "string"

    if kind == "value_object_dict":
        return {
            "type": "map",
            "values": _content_type(
                field, _named_record(field, all_elements, defined, import_path)
            ),
        }

    if field.get("type") in _COLLECTION_TYPES:
        item_type = _content_type(
            field, _TYPE_MAP.get(field.get("content_type", ""), "string")
        )
        if field["type"] == "Dict":
            return {"type": "map", "values": item_type}
        return {"type": "array", "items": item_type}

    return _scalar_avro_type(field)


def _named_record(
    field: Mapping[str, Any],
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
    import_path: ImportPath | None = None,
) -> Any:
    """Return the Avro record of a field's target, or its fullname.

    The fullname comes back once ``defined`` holds the record, or when
    ``import_path`` gives the target a file of its own.

    ``defined`` holds records by their Avro fullname (``namespace.Name``). A
    reference by the bare short name fails when the nested record's namespace
    differs from the enclosing record's. Avro resolves an unqualified name against
    the enclosing namespace. A shared-kernel value object reused across clusters
    would then resolve to a type that does not exist.
    """
    target_fqn = field.get("target", "")
    if not short_name(target_fqn):
        return {"type": "map", "values": "string"}

    # A target missing from ``all_elements`` still takes its namespace from its
    # FQN, the namespace its own file declares.
    target = dict(_record_target(field, all_elements) or {"fqn": target_fqn})
    # The target's own file declares this name and namespace, so a reference to
    # that file resolves to the record it defines.
    ref_name = _avro_name(target, target_fqn)
    namespace = _avro_namespace(target)
    fullname = f"{namespace}.{ref_name}"
    if fullname in defined or (import_path is not None and import_path(target_fqn)):
        return fullname
    defined.add(fullname)

    return {
        "type": "record",
        "name": ref_name,
        "namespace": namespace,
        "fields": _build_avro_fields(
            target.get("fields", {}), all_elements, defined, import_path
        ),
    }


def _build_avro_fields(
    fields: dict[str, dict[str, Any]],
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
    import_path: ImportPath | None = None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for fname, fspec in sorted(fields.items()):
        avro_type = _field_to_avro_type(fspec, all_elements, defined, import_path)
        full_type, default = _type_and_default(fspec, avro_type, all_elements)
        entry: dict[str, Any] = {"name": fname, "type": full_type}
        if default is not _NO_DEFAULT:
            entry["default"] = default

        if fspec.get("description"):
            entry["doc"] = fspec["description"]

        # Avro aliases let a reader on the new schema read data written under the
        # old name. The rename then stays backward-compatible on the wire, as well as
        # in Protean's read-time alias resolution.
        renamed_from = fspec.get("renamed_from")
        if renamed_from:
            entry["aliases"] = list(renamed_from)

        result.append(entry)
    return result


def generate_avro_schema(
    element: dict[str, Any],
    *,
    all_elements: dict[str, dict[str, Any]] | None = None,
    import_path: ImportPath | None = None,
) -> dict[str, Any]:
    """Generate an Avro record schema dict for a single IR element.

    Args:
        element: The IR element to emit as the schema's main record. Take it
            from an IR that ``resolve_shared_types`` returned, because a field
            with a shared type can leave out its type. The element is read as
            IR v0.5.0, so a field with no ``nullable`` key refuses ``None``
            unless it is a ``reference``.
        all_elements: An index from FQN to IR element, used to look up the
            fields of referenced value objects and entities. Take these from
            the same resolved IR.
        import_path: A lookup from a target FQN to the path of the ``.avsc``
            file that defines it, relative to the ``schemas/`` root. When the
            lookup returns a path, the schema names the target by its fullname
            and does not define it, so a reader loads that file first. When it
            returns ``None`` or ``""``, or no lookup is given, the schema
            defines the target as a nested record. A target whose fields the
            field entry carries is always a nested record.

    Raises:
        ValueError: Two value objects with one FQN and different fields would
            share a record.
    """
    # The defaults need the index as it is. A value object with a file of its own can
    # hold a target that shares its FQN with one this schema defines.
    _, import_path = _with_carried_targets(element, all_elements, import_path)
    name = _avro_name(element, element.get("fqn", ""))
    namespace = _avro_namespace(element)
    # ``defined`` starts with this record's fullname. The generator then emits a
    # value object field that points back to this record by name.
    defined: set[str] = {f"{namespace}.{name}"}

    schema: dict[str, Any] = {
        "type": "record",
        "name": name,
        "namespace": namespace,
        "fields": _build_avro_fields(
            element.get("fields", {}), all_elements or {}, defined, import_path
        ),
    }
    if element.get("description"):
        schema["doc"] = element["description"]
    return schema


def generate_avro_schemas(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Generate Avro schema dicts for every data-carrying element in the IR.

    Raises:
        ValueError: On the same name clash as :func:`generate_avro_schema`, or
            as :func:`~protean.ir.shared_types.resolve_shared_types` raises.
    """
    flat = _build_schema_elements(resolve_shared_types(ir))
    return {
        fqn: generate_avro_schema(element, all_elements=flat)
        for fqn, element in iter_data_elements(flat)
    }
