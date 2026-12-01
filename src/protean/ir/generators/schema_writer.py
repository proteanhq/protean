"""Functions that write the generated schema files and the IR baseline to disk."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from protean.ir.generators.avro import generate_avro_schema
from protean.ir.generators.base import short_name
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import (
    _build_flat_elements,
    generate_element_schema,
    iter_data_elements,
)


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


# A ``dict`` field refers to a target only when its values are a value
# object. An untyped dict carries no ``target``, and the walk skips it.
_PROTO_REFERENCE_KINDS = frozenset(
    {"value_object", "value_object_list", "has_one", "has_many", "dict"}
)


def _proto_references(
    fqn: str,
    flat: dict[str, dict[str, Any]],
    paths: dict[str, PurePosixPath],
) -> set[str]:
    """Return the elements with a file that the ``.proto`` file of ``fqn`` refers to.

    A target without a file is defined inside the referencing file, so its own
    references count as the referencing file's.
    """
    found: set[str] = set()
    seen = {fqn}
    pending = [fqn]
    while pending:
        current = pending.pop()
        for field in flat.get(current, {}).get("fields", {}).values():
            if field.get("kind") not in _PROTO_REFERENCE_KINDS:
                continue
            target = field.get("target", "")
            if not target or target in seen:
                continue
            seen.add(target)
            if target in paths:
                found.add(target)
            else:
                pending.append(target)
    return found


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


def _proto_import_lookups(
    flat: dict[str, dict[str, Any]],
    paths: dict[str, PurePosixPath],
) -> dict[str, Callable[[str], str | None]]:
    """Return the import lookup that the protobuf generator uses for each element, keyed by FQN.

    ``protoc`` rejects files that import each other in a cycle. Entities that
    refer to each other through ``HasOne`` or ``HasMany`` produce one. An
    element therefore never imports a file from its own cycle. The lookup
    returns ``None`` for those targets, and the generator defines them as
    nested messages.
    """
    import_paths = {fqn: path.as_posix() for fqn, path in paths.items()}
    graph = {fqn: _proto_references(fqn, flat, paths) for fqn in paths}
    reachable = {fqn: _reachable(fqn, graph) for fqn in paths}

    def lookup_for(fqn: str) -> Callable[[str], str | None]:
        cycle = {other for other in reachable[fqn] if fqn in reachable[other]}
        if not cycle:
            return import_paths.get
        return lambda target: None if target in cycle else import_paths.get(target)

    return {fqn: lookup_for(fqn) for fqn in paths}


def _reset_schemas_dir(output_dir: str | Path) -> Path:
    """Delete ``<output_dir>/schemas/`` and return its path, so a new run leaves no stale schema."""
    schemas_dir = Path(output_dir) / "schemas"
    if schemas_dir.exists():
        shutil.rmtree(schemas_dir)
    return schemas_dir


def write_schemas(
    ir: dict[str, Any],
    output_dir: str | Path,
    fmt: str = "json",
) -> list[Path]:
    """Write one schema file per data-carrying element of ``ir``, named with its version.

    The call clears ``<output_dir>/schemas/`` first, so no file from an earlier
    run stays. The files go in this layout::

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
    one such case. A ``.proto`` file imports each value object and entity file
    it uses. The import path is relative to ``schemas/``, so compile the tree
    with ``protoc -I <output_dir>/schemas``.

    Args:
        ir: The IR that ``IRBuilder.build()`` returns.
        output_dir: The root output directory, such as ``.protean``.
        fmt: ``"json"``, ``"avro"`` (``.avsc``) or ``"protobuf"`` (``.proto``).

    Returns:
        The absolute paths of the written files, sorted.

    Raises:
        ValueError: *fmt* is not a supported format, or two elements map to
            the same schema file.
    """
    if fmt not in _FORMATS:
        raise ValueError(
            f"Unknown schema format {fmt!r}; expected one of {sorted(_FORMATS)}."
        )

    schemas_dir = _reset_schemas_dir(output_dir)
    return sorted(_write_format(ir, schemas_dir, fmt))


def write_all_schemas(
    ir: dict[str, Any],
    output_dir: str | Path,
) -> list[Path]:
    """Write the JSON, Avro and Protobuf files side by side in one ``schemas/`` tree.

    The call clears ``<output_dir>/schemas/`` once. Use it to get every
    format. :func:`write_schemas` clears the tree on each call, so one call
    per format keeps only the last format.

    Args:
        ir: The IR that ``IRBuilder.build()`` returns.
        output_dir: The root output directory, such as ``.protean``.

    Returns:
        The absolute paths of the written files, sorted.

    Raises:
        ValueError: When two elements map to the same schema file.
    """
    schemas_dir = _reset_schemas_dir(output_dir)

    written: list[Path] = []
    for fmt in SUPPORTED_FORMATS:
        written.extend(_write_format(ir, schemas_dir, fmt))
    return sorted(written)


def _write_format(
    ir: dict[str, Any],
    schemas_dir: Path,
    fmt: str,
) -> list[Path]:
    """Write each data element's schema in ``fmt`` under ``schemas_dir``, and return the paths unsorted.

    The caller clears ``schemas_dir``, so several formats can share one tree.
    """
    ext, generate_one, serialize = _FORMATS[fmt]

    flat = _build_flat_elements(ir)
    paths = {
        fqn: _relative_schema_path(fqn, element, ir, ext)
        for fqn, element in iter_data_elements(flat)
    }
    _check_unique_paths(paths)

    # Protobuf files import the files of the value objects and entities they
    # reference, so the generator needs every written file's path. Only
    # elements that get a file are in the lookup, so no import can dangle.
    lookups: dict[str, Callable[[str], str | None]] = {}
    if fmt == "protobuf":
        lookups = _proto_import_lookups(flat, paths)

    written: list[Path] = []
    for fqn, element in iter_data_elements(flat):
        extra: dict[str, Any] = {}
        if fqn in lookups:
            extra["import_path"] = lookups[fqn]
        file_path = schemas_dir.joinpath(*paths[fqn].parts)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(
            serialize(generate_one(element, all_elements=flat, **extra)),
            encoding="utf-8",
        )
        written.append(file_path.resolve())

    return written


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
