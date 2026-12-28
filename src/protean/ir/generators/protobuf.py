"""Protocol Buffers (proto3) schema generation from IR elements."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from protean._deprecation import warn_from_registry
from protean.ir.generators.base import has_null_branch, module_path, short_name
from protean.ir.generators.schema import (
    _build_schema_elements,
    _with_carried_targets,
    iter_data_elements,
)
from protean.ir.shared_types import resolve_shared_types

_TIMESTAMP = ".google.protobuf.Timestamp"

# Integers map to int64 and floats to double, so an unbounded Python number is
# never narrowed. DateTime maps to Timestamp. Date maps to string, because the
# JSON form of a Date is an ISO 8601 date and Timestamp does not parse it.
_TYPE_MAP: dict[str, str] = {
    "String": "string",
    "Integer": "int64",
    "Float": "double",
    "Decimal": "string",
    "Boolean": "bool",
    "Date": "string",
    "DateTime": _TIMESTAMP,
    "Time": "string",
    "Duration": "string",
    "UUID": "string",
    "Bytes": "bytes",
}


def _scalar_proto_type(field: dict[str, Any]) -> str:
    return _TYPE_MAP.get(field.get("type", ""), "string")


# Resolves a referenced target fqn to the proto type name a field uses, and
# records in the given set any target that must be emitted as a sibling message.
_Resolver = Callable[[str, set[str]], str]


def _field_proto_type(
    field: dict[str, Any],
    resolve: _Resolver,
    referenced: set[str],
) -> tuple[str, bool]:
    """Return the proto type of an IR field and whether the field is repeated.

    ``resolve`` names a value object or entity target. It returns an imported
    type, or adds the target to ``referenced`` and returns a local name.
    """
    kind = field.get("kind", "standard")

    if kind in ("value_object", "has_one"):
        return resolve(field.get("target", ""), referenced), False
    if kind in ("value_object_list", "value_object_set", "has_many"):
        return resolve(field.get("target", ""), referenced), True
    if kind == "reference":
        return "string", False
    if kind == "value_object_dict":
        return f"map<string, {resolve(field.get('target', ''), referenced)}>", False
    if field.get("type") in ("List", "Set", "Dict"):
        item_type = _TYPE_MAP.get(field.get("content_type", ""), "string")
        if field["type"] == "Dict":
            return f"map<string, {item_type}>", False
        return item_type, True
    return _scalar_proto_type(field), False


def field_numbers(fields: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Return the proto3 field number of each field, keyed by field name.

    Numbers run from 1 to N in sorted field-name order, so the same fields
    always get the same numbers. Adding or removing a field can move the
    numbers of the fields that sort after it. Renaming a field can move its own
    number and the numbers of the fields between its old and new name.

    Within one ``__version__``, ``protean ir diff`` reports a moved field
    number on an event as breaking (``field_number_changed``). It skips the
    following, so their numbers can move when their fields change:

    - fact events and the other events the framework generates
    - the nested messages of the value objects an event holds
    - every other element
    """
    return {name: number for number, name in enumerate(sorted(fields), start=1)}


def _check_items_refuse_none(fqn: str, fields: dict[str, dict[str, Any]]) -> None:
    """Raise ``ValueError`` when a field of the element ``fqn`` has an item or value type that is a union with ``None``."""
    for fname, fspec in sorted(fields.items()):
        if fspec.get("content_nullable"):
            raise ValueError(
                f"Field {fname!r} of {fqn} accepts None as an item, and Protobuf "
                f"cannot carry a None item. Remove '| None' from the item type."
            )


def _message_body(
    name: str,
    fqn: str,
    fields: dict[str, dict[str, Any]],
    resolve: _Resolver,
    referenced: set[str],
) -> list[str]:
    """Return the lines of the message ``name``, which holds the fields of the element ``fqn``.

    Raises:
        ValueError: When the item or value type of a field is a union with ``None``.
    """
    _check_items_refuse_none(fqn, fields)
    lines = [f"message {name} {{"]
    numbers = field_numbers(fields)
    for fname, fspec in sorted(fields.items()):
        number = numbers[fname]
        proto_type, repeated = _field_proto_type(fspec, resolve, referenced)

        # A map field cannot carry a label, and proto3 rejects ``optional`` on a
        # repeated field.
        if proto_type.startswith("map<"):
            label = ""
        elif repeated:
            label = "repeated "
        elif has_null_branch(fspec):
            label = "optional "
        else:
            label = ""

        lines.append(f"  {label}{proto_type} {fname} = {number};")
    lines.append("}")
    return lines


def _local_type_name(
    ref_name: str, namespace: str, main_name: str, *, nested: bool
) -> str:
    """Return how a field names a message defined in the same file.

    ``main_name`` is the file's main message. With ``nested``, the other local
    messages are defined inside it. Otherwise they are its siblings in the
    ``namespace`` package.
    """
    # protoc defines a hidden ``<Field>Entry`` message for each map field and
    # looks a bare name up from the innermost message out, so a bare
    # ``LedgerEntry`` can name the hidden message of a ``ledger`` map. The full
    # name always reaches the real one.
    if not ref_name.endswith("Entry"):
        return ref_name
    if nested and ref_name != main_name:
        return f".{namespace}.{main_name}.{ref_name}"
    return f".{namespace}.{ref_name}"


def _map_entry_name(field_name: str) -> str:
    """Return the name ``protoc`` gives the hidden entry message of a map field."""
    words = [word for word in field_name.split("_") if word]
    return "".join(word[0].upper() + word[1:] for word in words) + "Entry"


def _declared_name(
    ref_name: str, main_name: str, entry_names: set[str], taken: set[str]
) -> str:
    """Return the name a referenced message is declared under in this file.

    ``entry_names`` holds the hidden entry message names of the main message's
    map fields, and is empty when referenced messages are siblings of the main
    message. ``taken`` holds the names other messages may be declared under.
    """
    # A message nested inside the main one shares its scope with those hidden
    # entry messages, so a value object named like one of them gets trailing
    # underscores, as many as it takes to clear every other message's name.
    if ref_name == main_name or ref_name not in entry_names:
        return ref_name
    declared = f"{ref_name}_"
    while declared in taken:
        declared += "_"
    return declared


def _referenced_blocks(
    referenced: set[str],
    main: tuple[str, str],
    flat: dict[str, dict[str, Any]],
    types: _TypeNames,
) -> list[list[str]]:
    """Return the message blocks of the referenced value objects and entities.

    ``main`` is the main message's ``(name, fqn)``. The blocks cover the
    references transitively, in a fixed order, with each message once.

    Raises:
        ValueError: When two targets with different FQNs would be declared
            under one name, or a target other than the element itself has the
            main message's name. It also raises as :func:`_message_body` does.
    """
    main_name, main_fqn = main
    ref_blocks: list[list[str]] = []
    # Declared name -> the FQN declared under it in this file. Keyed on the
    # declared name, because a renamed map-entry clash can land on a name
    # another target already has.
    declared = {main_name: main_fqn}
    queue = sorted(referenced)
    while queue:
        target_fqn = queue.pop(0)
        local_name = types._local_name(short_name(target_fqn))
        if types._is_self(target_fqn) or declared.get(local_name) == target_fqn:
            continue
        if local_name in declared:
            first, second = sorted((declared[local_name], target_fqn))
            raise ValueError(
                f"{first} and {second} would both be declared as message "
                f"{local_name!r} in the .proto file of {main_fqn}, so one would "
                f"replace the other. Give them distinct names."
            )
        declared[local_name] = target_fqn
        target = flat.get(target_fqn, {})
        nested_refs: set[str] = set()
        ref_blocks.append(
            _message_body(
                local_name,
                target_fqn,
                target.get("fields", {}),
                types._resolve,
                nested_refs,
            )
        )
        queue.extend(sorted(nested_refs))
    return ref_blocks


def _nest_blocks(main_block: list[str], ref_blocks: list[list[str]]) -> list[str]:
    """Return ``main_block`` with ``ref_blocks`` defined inside it."""
    # Nested inside the main message, a target with no file of its own gets a
    # name scoped to this message. As a sibling it would be defined again by
    # every other file in the package that uses it.
    nested = main_block[:-1]
    for block in ref_blocks:
        nested.extend(["", *(f"  {line}" for line in block)])
    nested.append("}")
    return nested


def generate_proto_schema(
    element: dict[str, Any],
    *,
    all_elements: dict[str, dict[str, Any]] | None = None,
    import_path: Callable[[str], str | None] | None = None,
) -> str:
    """Return the proto3 ``.proto`` text for one IR element.

    The element becomes the file's main message. A field that refers to the
    element itself names the main message.

    ``import_path`` decides where each referenced value object or entity is
    defined. When the lookup returns a path, the file imports that path and
    names the type by its full name, ``.<package>.<Name>``. The leading dot
    makes ``protoc`` resolve the name from the root, so a package such as
    ``a.a.a`` cannot shadow it. An imported type never collides with a local
    name.

    When the lookup returns ``None`` or ``""``, or the field entry carries the
    target's fields, the file defines the target as
    a message nested inside the main message. The nested message's full name
    includes the main message's name, so two files in one package never define
    it twice.

    When no lookup is given, the file defines every target as a sibling
    message and compiles on its own. This mode is deprecated, is removed in
    0.21.0, and emits ``RemovedInProtean021Warning``. Use
    ``write_schemas(..., fmt="protobuf")`` instead.

    A target defined in the file is declared under its short name. ``protoc``
    defines a hidden entry message for each map field of the main message. A
    nested target with the same name as one of those gets trailing underscores.

    A ``nullable`` field, and a ``reference`` field, takes the proto3
    ``optional`` label, which gives it explicit presence. The element is read as
    IR v0.5.0, so a field with no ``nullable`` key refuses ``None`` unless it is a
    ``reference``. List, set, has-many and value-object-list fields take ``repeated`` in its place, and a
    map field takes no label. A Date field maps to ``string``. A DateTime field
    maps to ``.google.protobuf.Timestamp``. The leading dot stops a package with
    a ``google`` part from shadowing it. The field numbers come from
    :func:`field_numbers`. The output is deterministic and sorted.

    Args:
        element: The IR element to emit as the file's main message. Take it
            from an IR that ``resolve_shared_types`` returned, because a field
            with a shared type can leave out its type.
        all_elements: An index from FQN to IR element, used to look up the
            fields of referenced value objects and entities. Take these from
            the same resolved IR.
        import_path: A lookup from a target FQN to the path of the ``.proto``
            file that defines it, relative to the ``schemas/`` root.

    Raises:
        ValueError: When two targets defined in this file would be declared
            under one name, or a target other than the element itself has the
            element's name. The message names both FQNs. It also raises when
            this file uses two value objects with one FQN and different fields,
            and a field entry carries the fields of one of them. It also raises
            when the item or value type of a field in this file is a union with
            ``None``, because Protobuf cannot carry a ``None`` item. That message
            names the field and the element that declares it.
    """
    if import_path is None:
        warn_from_registry(
            "generate_proto_schema_standalone",
            "generate_proto_schema() without import_path",
        )
    return _generate_proto_schema(
        element, all_elements=all_elements, import_path=import_path
    )


def _generate_proto_schema(
    element: dict[str, Any],
    *,
    all_elements: dict[str, dict[str, Any]] | None,
    import_path: Callable[[str], str | None] | None,
) -> str:
    """:func:`generate_proto_schema` without the deprecation warning."""
    flat, import_path = _with_carried_targets(element, all_elements, import_path)
    own_fqn = element.get("fqn", "")
    name = element.get("name", "") or short_name(own_fqn)
    namespace = module_path(own_fqn) or "protean"

    nested = import_path is not None
    entry_names = _map_entry_names(element) if nested else set()
    types = _TypeNames(
        own_fqn,
        name,
        namespace,
        entry_names,
        {name, *entry_names, *(short_name(fqn) for fqn in flat)},
        import_path,
    )

    referenced: set[str] = set()
    main_block = _message_body(
        name, own_fqn or name, element.get("fields", {}), types._resolve, referenced
    )
    ref_blocks = _referenced_blocks(referenced, (name, own_fqn or name), flat, types)

    if nested and ref_blocks:
        message_blocks = [_nest_blocks(main_block, ref_blocks)]
    else:
        message_blocks = [main_block, *ref_blocks]

    return _render_proto_file(namespace, types.imports, message_blocks)


def _map_entry_names(element: dict[str, Any]) -> set[str]:
    return {
        _map_entry_name(fname)
        for fname, fspec in element.get("fields", {}).items()
        if fspec.get("kind") == "value_object_dict" or fspec.get("type") == "Dict"
    }


class _TypeNames:
    """Name the proto type of each target one ``.proto`` file references.

    ``imports`` collects the paths of the files the resolved names come from.
    """

    def __init__(
        self,
        own_fqn: str,
        name: str,
        namespace: str,
        entry_names: set[str],
        taken: set[str],
        import_path: Callable[[str], str | None] | None,
    ) -> None:
        self._own_fqn = own_fqn
        self._name = name
        self._namespace = namespace
        self._entry_names = entry_names
        self._taken = taken
        self._import_path = import_path
        self.imports: set[str] = set()

    def _is_self(self, target_fqn: str) -> bool:
        """Return whether ``target_fqn`` names this file's main message."""
        # An element without an fqn can only be matched by its name.
        if self._own_fqn:
            return target_fqn == self._own_fqn
        return short_name(target_fqn) == self._name

    def _local_name(self, ref_name: str) -> str:
        """Return the name a target defined in this file is declared under."""
        return _declared_name(ref_name, self._name, self._entry_names, self._taken)

    def _resolve(self, target_fqn: str, referenced: set[str]) -> str:
        """Return the proto type that names ``target_fqn`` in this file.

        A target defined in this file is added to ``referenced``. For a target
        imported from another file, the method adds that file's path to
        ``imports``.
        """
        ref_name = short_name(target_fqn)
        if not ref_name:
            return "map<string, string>"
        nested = self._import_path is not None
        if self._is_self(target_fqn):
            # The main message is declared under the element's name, which
            # can differ from the short name of its fqn.
            return _local_type_name(
                self._name, self._namespace, self._name, nested=nested
            )
        path = self._import_path(target_fqn) if self._import_path else None
        if not path:
            referenced.add(target_fqn)
            return _local_type_name(
                self._local_name(ref_name),
                self._namespace,
                self._name,
                nested=nested,
            )
        self.imports.add(path)
        return f".{module_path(target_fqn) or 'protean'}.{ref_name}"


def _render_proto_file(
    namespace: str, imports: set[str], message_blocks: list[list[str]]
) -> str:
    """Join the header, the imports and the message blocks into file text."""
    if any(_TIMESTAMP in line for block in message_blocks for line in block):
        imports.add("google/protobuf/timestamp.proto")

    header = ['syntax = "proto3";', f"package {namespace};"]
    header.extend(f'import "{path}";' for path in sorted(imports))

    parts = ["\n".join(header)]
    parts.extend("\n".join(block) for block in message_blocks)
    return "\n\n".join(parts) + "\n"


def generate_proto_schemas(ir: dict[str, Any]) -> dict[str, str]:
    """Return the ``.proto`` text of every data-carrying element in the IR, keyed by FQN.

    Deprecated: each call emits ``RemovedInProtean021Warning`` once. Use
    ``write_schemas(..., fmt="protobuf")`` instead. It writes files that import
    each other.

    The result carries no file paths, so each text compiles on its own. The
    referenced value objects and entities become sibling messages. No text
    imports another.

    Raises:
        ValueError: As :func:`generate_proto_schema` raises for any element, or
            as :func:`~protean.ir.shared_types.resolve_shared_types` raises.
    """
    warn_from_registry("generate_proto_schemas", "generate_proto_schemas()")
    flat = _build_schema_elements(resolve_shared_types(ir))
    return {
        fqn: _generate_proto_schema(element, all_elements=flat, import_path=None)
        for fqn, element in iter_data_elements(flat)
    }
