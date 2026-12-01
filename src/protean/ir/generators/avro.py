"""Generator for Apache Avro schema dicts (``.avsc`` content) from IR element dicts.

Conventions:

- Each element becomes an Avro ``record`` whose ``namespace`` is the element's
  module.
- An optional field becomes a ``["null", <type>]`` union with ``"default": null``.
  Null comes first because Avro requires a union default to match the first branch.
- ``Identifier`` maps to a plain ``string`` with no logical type, because an
  identifier can hold any string and is not limited to a UUID.
- A nested value object or entity becomes a named record. The schema defines it
  once and refers to it by fullname (``namespace.Name``) after that, so a value
  object reused across namespaces still resolves.
- Fields appear in sorted order, so the output is deterministic.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from protean.ir.generators.base import module_path, short_name
from protean.ir.generators.schema import _build_flat_elements, iter_data_elements

# ``Integer`` maps to ``long`` (64-bit) because a Python int is unbounded and a
# 32-bit ``int`` would truncate it without an error. ``Float`` maps to ``double``
# for the same reason.

_TYPE_MAP: dict[str, Any] = {
    "String": "string",
    "Text": "string",
    "Status": "string",
    "Identifier": "string",
    "Integer": "long",
    "Float": "double",
    "Decimal": "string",
    "Boolean": "boolean",
    "Date": {"type": "int", "logicalType": "date"},
    "DateTime": {"type": "long", "logicalType": "timestamp-millis"},
    "Auto": "string",
}


def _avro_namespace(element: dict[str, Any]) -> str:
    return module_path(element.get("fqn", "")) or "protean"


def _scalar_avro_type(field: dict[str, Any]) -> Any:
    """Return the Avro type of a scalar or auto IR field, without the optional union."""
    ir_type = field.get("type", "")
    if field.get("kind") == "auto" or ir_type == "Auto":
        return "long" if field.get("increment") else "string"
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


_NO_DEFAULT = object()


def _decimal_avro_default(default: Any, avro_type: Any) -> Any:
    """Encode a Decimal field's IR default for its Avro representation.

    Returns ``_NO_DEFAULT`` when the Avro type cannot hold the value, because
    an Avro default must match the field's type.
    """
    if default is None:
        return _NO_DEFAULT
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


def _required_field_default(field: dict[str, Any], avro_type: Any) -> Any:
    """Return the Avro default for a required IR field, or ``_NO_DEFAULT``."""
    if "default" not in field or field["default"] == "<callable>":
        return _NO_DEFAULT
    if field.get("type") == "Decimal":
        return _decimal_avro_default(field["default"], avro_type)
    return field["default"]


def has_emittable_default(field: dict[str, Any]) -> bool:
    """Return whether the Avro schema gives a required ``field`` a default.

    The compatibility classifier calls this function. Its verdict then matches the
    schema this module generates.
    """
    return _required_field_default(field, _scalar_avro_type(field)) is not _NO_DEFAULT


def _field_to_avro_type(
    field: dict[str, Any],
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
) -> Any:
    """Return the Avro type of an IR field, without the optional union.

    ``defined`` holds the record names this schema has already emitted. A repeated
    value object or entity reference is emitted by name, because Avro rejects a
    duplicate record definition.
    """
    kind = field.get("kind", "standard")

    if kind in ("value_object", "has_one"):
        return _named_record(field.get("target", ""), all_elements, defined)

    if kind in ("value_object_list", "has_many"):
        return {
            "type": "array",
            "items": _named_record(field.get("target", ""), all_elements, defined),
        }

    if kind == "reference":
        return "string"

    if kind == "list":
        content_type = field.get("content_type")
        items = _TYPE_MAP.get(content_type, "string") if content_type else "string"
        return {"type": "array", "items": items}

    if kind == "dict":
        target = field.get("target")
        if target:
            return {
                "type": "map",
                "values": _named_record(target, all_elements, defined),
            }
        return {"type": "map", "values": "string"}

    return _scalar_avro_type(field)


def _named_record(
    target_fqn: str,
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
) -> Any:
    """Return a nested element's Avro record, or its fullname once ``defined`` holds it.

    ``defined`` holds records by their Avro fullname (``namespace.Name``). A
    reference by the bare short name fails when the nested record's namespace
    differs from the enclosing record's. Avro resolves an unqualified name against
    the enclosing namespace. A shared-kernel value object reused across clusters
    would then resolve to a type that does not exist.
    """
    ref_name = short_name(target_fqn)
    if not ref_name:
        return {"type": "map", "values": "string"}

    target = all_elements.get(target_fqn, {})
    namespace = _avro_namespace(target)
    fullname = f"{namespace}.{ref_name}"
    if fullname in defined:
        return fullname
    defined.add(fullname)

    return {
        "type": "record",
        "name": ref_name,
        "namespace": namespace,
        "fields": _build_avro_fields(target.get("fields", {}), all_elements, defined),
    }


def _build_avro_fields(
    fields: dict[str, dict[str, Any]],
    all_elements: dict[str, dict[str, Any]],
    defined: set[str],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for fname, fspec in sorted(fields.items()):
        avro_type = _field_to_avro_type(fspec, all_elements, defined)
        entry: dict[str, Any] = {"name": fname}

        is_required = fspec.get("required") or fspec.get("identifier")

        if is_required:
            entry["type"] = avro_type
            default = _required_field_default(fspec, avro_type)
            if default is not _NO_DEFAULT:
                entry["default"] = default
        else:
            # A null-first union can only default to null, so a non-null IR default
            # is dropped.
            entry["type"] = ["null", avro_type]
            entry["default"] = None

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
) -> dict[str, Any]:
    """Generate an Avro record schema dict for a single IR element."""
    flat = all_elements or {}
    name = element.get("name", "") or short_name(element.get("fqn", ""))
    namespace = _avro_namespace(element)
    # ``defined`` starts with this record's fullname. The generator then emits a
    # value object field that points back to this record by name.
    defined: set[str] = {f"{namespace}.{name}"}

    schema: dict[str, Any] = {
        "type": "record",
        "name": name,
        "namespace": namespace,
        "fields": _build_avro_fields(element.get("fields", {}), flat, defined),
    }
    if element.get("description"):
        schema["doc"] = element["description"]
    return schema


def generate_avro_schemas(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Generate Avro schema dicts for every data-carrying element in the IR."""
    flat = _build_flat_elements(ir)
    return {
        fqn: generate_avro_schema(element, all_elements=flat)
        for fqn, element in iter_data_elements(flat)
    }
