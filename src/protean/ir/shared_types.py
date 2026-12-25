"""Resolve the shared types an IR's fields name into each field's own entry."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

# These keys describe the ``shared_types`` entry itself, and no field takes them.
_ENTRY_KEYS = frozenset({"name", "shared_type", "targets"})

# The field kinds that take a shared type's ``target``. A field of another kind
# keeps its own ``type``, such as a process manager's field that holds a value
# object.
_VALUE_OBJECT_KINDS = frozenset(
    {"value_object", "value_object_list", "value_object_set", "value_object_dict"}
)


def resolve_shared_types(ir: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of ``ir`` in which each field also carries its shared type's keys.

    A field with ``shared_type`` gets the type keys and the options of that
    entry in ``shared_types``, and of each shared type the entry is built from,
    with the two exceptions below.
    The shared type's validators come first. ``error_messages`` merge by key,
    and the field's text wins. The field keeps its own value of any other key.
    A field of kind ``auto`` gets no ``type``, and only a value object field, or
    a collection of value objects, gets ``target``. The ``shared_types`` section and
    each ``content_shared_type`` stay as written.

    Pass each IR once. A second pass repeats every shared validator.

    Raises:
        ValueError: A field or an entry names a shared type that
            ``shared_types`` does not hold, or a shared type is built from
            itself. ``shared_types`` or one of its entries is not a mapping, or
            an entry's ``validators`` is not a list or its ``error_messages``
            is not a mapping.
    """
    resolved = copy.deepcopy(dict(ir))
    section = resolved.get("shared_types", {})
    _check_shapes(section)
    for name, entry in section.items():
        shared_type_keys(name, section)
        _check_item_type(entry, section)
    for key, value in resolved.items():
        if key != "shared_types":
            _resolve_fields_under(value, section)
    return resolved


def shared_type_keys(name: str, section: Mapping[str, Any]) -> dict[str, Any]:
    """Return the type keys and options of the shared type ``name``, with those of each type it is built from.

    Raises:
        ValueError: The section does not hold ``name`` or a type it is built
            from, or one of these types is built from itself.
    """
    chain: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    current: str | None = name
    while current is not None:
        if current in seen:
            raise ValueError(f"The shared type `{current}` is built from itself.")
        _check_held(current, section)
        seen.add(current)
        chain.append(section[current])
        current = section[current].get("shared_type")

    keys: dict[str, Any] = {}
    for entry in reversed(chain):
        own = {key: value for key, value in entry.items() if key not in _ENTRY_KEYS}
        keys = _combine(keys, own)
    return keys


def _check_shapes(section: Any) -> None:
    """Raise ``ValueError`` when ``shared_types``, an entry in it or an entry's validators or messages has the wrong shape."""
    _check_shape("`shared_types` section", section, Mapping)
    for name, entry in section.items():
        _check_shape(f"shared type `{name}`", entry, Mapping)
        for key, shape in (("validators", list), ("error_messages", Mapping)):
            if key in entry:
                _check_shape(f"`{key}` of the shared type `{name}`", entry[key], shape)


def _check_shape(label: str, value: Any, shape: type) -> None:
    if not isinstance(value, shape):
        # A wrong shape gets the same ``ValueError`` as every other malformed IR.
        raise ValueError(  # noqa: TRY004
            f"The {label} in the IR must be a {shape.__name__.lower()}, and it is {value!r}."
        )


def _check_held(name: str, section: Mapping[str, Any]) -> None:
    if name not in section:
        raise ValueError(
            f"The IR names the shared type `{name}`, and its "
            f"`shared_types` section does not hold it."
        )


def _check_item_type(entry: Mapping[str, Any], section: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when ``section`` does not hold the entry's item type."""
    if "content_shared_type" in entry:
        _check_held(entry["content_shared_type"], section)


def _resolve_fields_under(node: Any, section: Mapping[str, Any]) -> None:
    """Resolve, in place, the field entries of every element under ``node``."""
    if isinstance(node, list):
        for item in node:
            _resolve_fields_under(item, section)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        # An index lists its field names under the same key.
        if key == "fields" and isinstance(value, dict):
            node[key] = {
                name: _resolve_field(field, section) for name, field in value.items()
            }
        else:
            _resolve_fields_under(value, section)


def _resolve_field(field: Any, section: Mapping[str, Any]) -> Any:
    if not isinstance(field, dict):
        return field
    _check_item_type(field, section)
    if "shared_type" not in field:
        return field
    shared = shared_type_keys(field["shared_type"], section)
    kind = field.get("kind")
    if kind == "auto":
        shared.pop("type", None)
    if kind not in _VALUE_OBJECT_KINDS:
        shared.pop("target", None)
    return dict(sorted(_combine(shared, field).items()))


def _combine(inner: Mapping[str, Any], outer: Mapping[str, Any]) -> dict[str, Any]:
    """Return the keys of both, with ``outer`` winning except where the two add up."""
    combined = {**inner, **outer}
    if "validators" in inner and "validators" in outer:
        combined["validators"] = [*inner["validators"], *outer["validators"]]
    if "error_messages" in inner and "error_messages" in outer:
        combined["error_messages"] = {
            **inner["error_messages"],
            **outer["error_messages"],
        }
    return copy.deepcopy(combined)
