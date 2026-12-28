"""Functions that write the generated schema files and the IR baseline to disk."""

from __future__ import annotations

import json
import posixpath
import shutil
import urllib.parse
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from protean.ir.generators.avro import generate_avro_schema
from protean.ir.generators.base import short_name
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import (
    _build_schema_elements,
    _iter_targets,
    generate_element_schema,
    iter_data_elements,
)
from protean.ir.shared_types import resolve_shared_types


def _serialize_json(schema: Any) -> str:
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


# Format name -> (file extension, single-element generator, serializer).
_FORMATS: dict[str, tuple[str, Callable[..., Any], Callable[[Any], str]]] = {
    "json": ("json", generate_element_schema, _serialize_json),
    "avro": ("avsc", generate_avro_schema, _serialize_json),
    "protobuf": ("proto", generate_proto_schema, str),
}

# The schema formats that ``write_schemas`` and the CLI ``--format`` option accept.
SUPPORTED_FORMATS: tuple[str, ...] = tuple(_FORMATS)


_ELEMENT_TYPE_TO_DIR: dict[str, str] = {
    "AGGREGATE": "aggregates",
    "ENTITY": "entities",
    "VALUE_OBJECT": "value_objects",
    "COMMAND": "commands",
    "EVENT": "events",
}


def _cluster_for_fqn(fqn: str, ir: dict[str, Any]) -> str | None:
    """Return the short name of the aggregate that owns ``fqn``, or ``None``."""
    for cluster_fqn, cluster in ir.get("clusters", {}).items():
        agg = cluster.get("aggregate", {})
        if agg.get("fqn") == fqn:
            return short_name(cluster_fqn)

        for section in ("entities", "value_objects", "commands", "events"):
            if fqn in cluster.get(section, {}):
                return short_name(cluster_fqn)

    return None


def _relative_schema_path(
    fqn: str,
    element: dict[str, Any],
    ir: dict[str, Any],
    ext: str,
) -> PurePosixPath:
    """Return where the schema file of ``element`` goes, relative to ``schemas/``.

    The writer and the imports of the protobuf generator both use this path,
    so they agree.
    """
    name = element.get("name", "") or short_name(fqn)
    version = int(element.get("__version__", 1))
    filename = f"{name}.v{version}.{ext}"

    if element.get("element_type", "").upper() == "PROJECTION":
        return PurePosixPath("projections", filename)

    if fqn in ir.get("value_objects", {}):
        return PurePosixPath("value_objects", filename)

    cluster_name = _cluster_for_fqn(fqn, ir) or short_name(fqn)
    subdir = _ELEMENT_TYPE_TO_DIR.get(element.get("element_type", "").upper(), "other")
    return PurePosixPath(cluster_name, subdir, filename)


def _check_unique_paths(paths: dict[str, PurePosixPath]) -> None:
    """Raise ``ValueError`` when two elements map to the same schema file.

    Two elements with the same short name in one cluster map to one path. So
    do two aggregates, two projections or two unplaced value objects with the
    same short name in different modules. Without the check, the second file
    would replace the first with no warning.
    """
    by_path: dict[PurePosixPath, list[str]] = {}
    for fqn, path in paths.items():
        by_path.setdefault(path, []).append(fqn)
    clashes = {path: fqns for path, fqns in by_path.items() if len(fqns) > 1}
    if clashes:
        details = "; ".join(
            f"{path.as_posix()}: {', '.join(fqns)}"
            for path, fqns in sorted(clashes.items())
        )
        raise ValueError(
            f"Several elements map to the same schema file, so one would "
            f"overwrite the other. Give them distinct names. {details}"
        )


def _file_references(
    fqn: str,
    flat: dict[str, dict[str, Any]],
    import_paths: dict[str, str],
) -> set[str]:
    """Return the elements whose own files the file of ``fqn`` refers to.

    The result leaves out each target that the file defines itself: one without a
    file, and one whose fields a field entry carries. The references of such a
    target count as the file's own.
    """
    fields = flat.get(fqn, {}).get("fields", {})
    targets: set[str] = set()
    defined_here = {fqn}
    for target, _, is_carried in _iter_targets(fields, flat, import_paths.get):
        targets.add(target)
        if is_carried:
            defined_here.add(target)
    return {target for target in targets - defined_here if target in import_paths}


def _reachable(start: str, graph: dict[str, set[str]]) -> set[str]:
    """Return every node reachable from ``start`` in one or more steps."""
    found: set[str] = set()
    pending = list(graph.get(start, ()))
    while pending:
        node = pending.pop()
        if node not in found:
            found.add(node)
            pending.extend(graph.get(node, ()))
    return found


def _import_lookups(
    flat: dict[str, dict[str, Any]],
    paths: dict[str, PurePosixPath],
) -> dict[str, Callable[[str], str | None]]:
    """Return the import lookup of each element, keyed by FQN, for Protobuf and Avro.

    The lookup maps a target FQN to its file's path under ``schemas/``.
    ``protoc`` rejects files that import each other in a cycle. Value objects
    or entities that refer to each other produce one. An element therefore
    never imports a file from its own cycle. The lookup returns ``None`` for
    those targets, and the generator defines them as nested messages or
    records.
    """
    import_paths = {fqn: path.as_posix() for fqn, path in paths.items()}
    graph = {fqn: _file_references(fqn, flat, import_paths) for fqn in paths}
    reachable = {fqn: _reachable(fqn, graph) for fqn in paths}

    def lookup_for(fqn: str) -> Callable[[str], str | None]:
        cycle = {other for other in reachable[fqn] if fqn in reachable[other]}
        if not cycle:
            return import_paths.get
        return lambda target: None if target in cycle else import_paths.get(target)

    return {fqn: lookup_for(fqn) for fqn in paths}


def _json_ref_lookups(
    flat: dict[str, dict[str, Any]],
    paths: dict[str, PurePosixPath],
) -> dict[str, Callable[[str], str | None]]:
    """Return the ``$ref`` lookup of each element, keyed by FQN, for JSON Schema.

    The lookup maps a target FQN to its file's path relative to the
    referencing file's directory, percent-encoded as a URI reference. A JSON
    Schema ``$ref`` may form a cycle, so elements that refer to each other
    point to each other's files. A reference to the element itself resolves
    to its own file name.
    """

    def lookup_for(fqn: str) -> Callable[[str], str | None]:
        base = paths[fqn].parent.as_posix()

        def lookup(target: str) -> str | None:
            if target not in paths:
                return None
            # A validator resolves the $ref as a URI, so a non-ASCII class
            # name must be percent-encoded to match the file's URI.
            return urllib.parse.quote(posixpath.relpath(paths[target].as_posix(), base))

        return lookup

    return {fqn: lookup_for(fqn) for fqn in paths}


# Format name -> (generator keyword, builder of the per-element lookups).
# Only elements that get a file are in a lookup, so no reference can dangle.
_REFERENCE_LOOKUPS: dict[
    str,
    tuple[
        str,
        Callable[
            [dict[str, dict[str, Any]], dict[str, PurePosixPath]],
            dict[str, Callable[[str], str | None]],
        ],
    ],
] = {
    "json": ("ref_path", _json_ref_lookups),
    "avro": ("import_path", _import_lookups),
    "protobuf": ("import_path", _import_lookups),
}


def _reset_schemas_dir(output_dir: str | Path) -> Path:
    """Delete ``<output_dir>/schemas/`` and return its path, so a new run leaves no stale schema."""
    schemas_dir = Path(output_dir) / "schemas"
    if schemas_dir.exists():
        shutil.rmtree(schemas_dir)
    return schemas_dir


def _replace_schemas(
    texts: dict[PurePosixPath, str], output_dir: str | Path
) -> list[Path]:
    """Replace the files under ``<output_dir>/schemas/`` with ``texts``, and return their sorted absolute paths."""
    schemas_dir = _reset_schemas_dir(output_dir)
    written: list[Path] = []
    for path, text in texts.items():
        file_path = schemas_dir.joinpath(*path.parts)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(text, encoding="utf-8")
        written.append(file_path.resolve())
    return sorted(written)


def write_schemas(
    ir: dict[str, Any],
    output_dir: str | Path,
    fmt: str = "json",
) -> list[Path]:
    """Write one schema file per data-carrying element of ``ir``, named with its version.

    The call clears ``<output_dir>/schemas/`` before it writes, so no file from an
    earlier run stays. When the call raises ``ValueError``, that directory keeps its
    files. The files go in this layout::

        <output_dir>/schemas/
        ├── <aggregate_short_name>/
        │   ├── aggregates/
        │   │   └── Order.v1.json
        │   ├── commands/
        │   │   └── PlaceOrder.v1.json
        │   ├── entities/
        │   │   └── LineItem.v1.json
        │   ├── events/
        │   │   └── OrderPlaced.v2.json
        │   └── value_objects/
        │       └── Money.v1.json
        ├── projections/
        │   └── OrderDashboard.v1.json
        └── value_objects/
            └── ShippingAddress.v1.json

    A value object that no cluster places goes under the top-level
    ``value_objects/`` directory. A value object that only projections hold is
    one such case. A value object that Protean built from an entity or
    another value object and the domain does not register gets no file, so each file that uses it defines it.
    A registered value object with the same FQN and fields shares that
    definition in a file that uses both. Each file refers to the file of every
    other value object and entity it uses, except in the cycle case below:

    - A JSON Schema file holds a ``$ref`` to the file's path, relative to the
      referencing file.
    - An Avro file names the record by its fullname (``namespace.Name``). A
      reader loads the referenced file first.
    - A ``.proto`` file imports the file. The import path is relative to
      ``schemas/``, so compile the tree with ``protoc -I <output_dir>/schemas``.

    In Avro and Protobuf, elements that refer to each other form a cycle. Each
    file of a cycle defines every record or message of the cycle, nested.

    Args:
        ir: The IR that ``IRBuilder.build()`` returns.
        output_dir: The root output directory, such as ``.protean``.
        fmt: ``"json"``, ``"avro"`` (``.avsc``) or ``"protobuf"`` (``.proto``).

    Returns:
        The absolute paths of the written files, sorted.

    Raises:
        ValueError: *fmt* is not a supported format, two elements map to
            the same schema file, or two value objects with one FQN and
            different fields would share a definition. With ``"protobuf"``, also
            when the item or value type of a field is a union with ``None``. It
            also raises as
            :func:`~protean.ir.generators.protobuf.generate_proto_schema` and
            :func:`~protean.ir.shared_types.resolve_shared_types` do. When a
            schema cannot be generated, the call writes no file.
    """
    if fmt not in _FORMATS:
        raise ValueError(
            f"Unknown schema format {fmt!r}; expected one of {sorted(_FORMATS)}."
        )

    return _replace_schemas(_schema_texts(resolve_shared_types(ir), fmt), output_dir)


def write_all_schemas(
    ir: dict[str, Any],
    output_dir: str | Path,
) -> list[Path]:
    """Write the JSON, Avro and Protobuf files side by side in one ``schemas/`` tree.

    The call clears ``<output_dir>/schemas/`` once, and leaves it as it is when
    a JSON or Avro schema raises ``ValueError``. Use it to get every format.
    :func:`write_schemas` clears the tree on each call, so one call per format
    keeps only the last format.

    Args:
        ir: The IR that ``IRBuilder.build()`` returns.
        output_dir: The root output directory, such as ``.protean``.

    Returns:
        The absolute paths of the written files, sorted.

    Raises:
        ValueError: When two elements map to the same schema file, when two
            value objects with one FQN and different fields would share a
            definition, or when the item or value type of a field is a union with
            ``None``, which Protobuf cannot carry. It also raises as
            :func:`~protean.ir.generators.protobuf.generate_proto_schema` and
            :func:`~protean.ir.shared_types.resolve_shared_types` do. When a
            Protobuf schema cannot be generated, the call writes the JSON and Avro
            files and no ``.proto`` file.
    """
    ir = resolve_shared_types(ir)
    texts: dict[PurePosixPath, str] = {}
    for fmt in SUPPORTED_FORMATS:
        if fmt != "protobuf":
            texts.update(_schema_texts(ir, fmt))
    # Protobuf refuses some fields that the other formats accept. Its failure
    # still leaves the files of the other formats.
    try:
        texts.update(_schema_texts(ir, "protobuf"))
    finally:
        written = _replace_schemas(texts, output_dir)
    return written


def _schema_texts(ir: dict[str, Any], fmt: str) -> dict[PurePosixPath, str]:
    """Return each data element's schema in ``fmt``, keyed by its path under ``schemas/``.

    The caller resolves the shared types of ``ir``.
    """
    ext, generate_one, serialize = _FORMATS[fmt]

    flat = _build_schema_elements(ir)
    paths = {
        fqn: _relative_schema_path(fqn, element, ir, ext)
        for fqn, element in iter_data_elements(flat)
    }
    _check_unique_paths(paths)

    keyword, build_lookups = _REFERENCE_LOOKUPS[fmt]
    lookups = build_lookups(flat, paths)

    return {
        paths[fqn]: serialize(
            generate_one(element, all_elements=flat, **{keyword: lookups[fqn]})
        )
        for fqn, element in iter_data_elements(flat)
    }


def write_ir(
    ir: dict[str, Any],
    output_dir: str | Path,
) -> Path:
    """Write the canonical IR baseline to ``<output_dir>/ir.json`` and return its absolute path.

    The baseline leaves out the ``generated_at`` timestamp. A committed
    ``.protean/ir.json`` therefore changes only when the domain contract
    changes.
    ``protean ir show --canonical`` and the ``--fix`` staleness hook write the
    same canonical form, so every baseline writer produces identical bytes.

    Args:
        ir: The IR that ``IRBuilder.build()`` returns.
        output_dir: The root output directory, such as ``.protean``.
    """
    from protean.ir.constants import canonical_ir_json  # noqa: PLC0415

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    file_path = output / "ir.json"
    file_path.write_text(
        canonical_ir_json(ir) + "\n",
        encoding="utf-8",
    )
    return file_path.resolve()
