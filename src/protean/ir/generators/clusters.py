"""Generator for a Mermaid ``classDiagram`` of the aggregate clusters in an IR dict."""

from __future__ import annotations

from typing import Any

from protean.ir.generators.base import (
    mermaid_escape,
    mermaid_field_summary,
    sanitize_mermaid_id,
    short_name,
)
from protean.ir.shared_types import resolve_shared_types


def _render_class(
    name: str,
    element: dict[str, Any],
    *,
    stereotype: str = "",
) -> list[str]:
    sid = sanitize_mermaid_id(name)
    display = short_name(name)
    lines: list[str] = []
    lines.append(f'    class {sid}["{display}"] {{')

    if stereotype:
        lines.append(f"        <<{stereotype}>>")

    fields = element.get("fields", {})
    for fname, fspec in sorted(fields.items()):
        summary = mermaid_field_summary(fspec)
        lines.append(f"        +{mermaid_escape(fname)} {summary}")

    lines.append("    }")
    return lines


def _aggregate_stereotype(aggregate: dict[str, Any]) -> str:
    options = aggregate.get("options", {})
    parts: list[str] = ["Aggregate"]
    if options.get("is_event_sourced"):
        parts.append("EventSourced")
    if options.get("fact_events"):
        parts.append("FactEvents")
    return ", ".join(parts)


def _render_invariant_notes(sid: str, invariants: dict[str, list[Any]]) -> list[str]:
    """Render each pre and post invariant name as a ``note for`` line on class ``sid``.

    Mermaid's ``classDiagram`` fails to parse a ``note for`` text without quotes, so
    each name is always double-quoted. An entry is a ``{"name", "hash"}`` dict, or
    a name string in an IR built before invariants carried a hash.
    """
    names = [
        entry if isinstance(entry, str) else entry["name"]
        for entry in invariants.get("pre", []) + invariants.get("post", [])
    ]
    if not names:
        return []
    return [f'    note for {sid} "{name.replace(chr(34), "#quot;")}"' for name in names]


def _render_cluster(
    cluster_fqn: str,
    cluster: dict[str, Any],
) -> list[str]:
    lines: list[str] = []
    agg = cluster["aggregate"]
    agg_sid = sanitize_mermaid_id(cluster_fqn)

    stereotype = _aggregate_stereotype(agg)
    lines.extend(_render_class(cluster_fqn, agg, stereotype=stereotype))
    lines.extend(_render_invariant_notes(agg_sid, agg.get("invariants", {})))

    for entity_fqn, entity in sorted(cluster.get("entities", {}).items()):
        entity_sid = sanitize_mermaid_id(entity_fqn)
        lines.extend(_render_class(entity_fqn, entity, stereotype="Entity"))
        lines.extend(_render_invariant_notes(entity_sid, entity.get("invariants", {})))

        for fname, fspec in sorted(agg.get("fields", {}).items()):
            if fspec.get("kind") == "has_many" and fspec.get("target") == entity_fqn:
                lines.append(
                    f'    {agg_sid} "1" o-- "*" {entity_sid} : {mermaid_escape(fname)}'
                )

    for vo_fqn, vo in sorted(cluster.get("value_objects", {}).items()):
        vo_sid = sanitize_mermaid_id(vo_fqn)
        lines.extend(_render_class(vo_fqn, vo, stereotype="ValueObject"))
        lines.extend(_render_invariant_notes(vo_sid, vo.get("invariants", {})))

        for fname, fspec in sorted(agg.get("fields", {}).items()):
            if (
                fspec.get("kind") in _VALUE_OBJECT_KINDS
                and fspec.get("target") == vo_fqn
            ):
                lines.append(f"    {agg_sid} *-- {vo_sid} : {mermaid_escape(fname)}")

    return lines


_VALUE_OBJECT_KINDS = frozenset(
    {"value_object", "value_object_list", "value_object_set", "value_object_dict"}
)


def _references_out_of_cluster(
    source_fqn: str,
    fields: dict[str, Any],
    cluster_fqn: str,
) -> list[tuple[str, str, str]]:
    """Return ``(source_fqn, target, field_name)`` for each cross-cluster reference."""
    refs: list[tuple[str, str, str]] = []
    for fname, fspec in fields.items():
        if fspec.get("kind") == "reference":
            target = fspec.get("target", "")
            if target and target != cluster_fqn:
                refs.append((source_fqn, target, fname))
    return refs


def _collect_cross_references(
    ir: dict[str, Any],
) -> list[tuple[str, str, str]]:
    """Return a sorted list of the reference fields that point to another aggregate.

    Each item is ``(source_fqn, target_fqn, field_name)``, and its source is an
    aggregate or an entity.
    """
    refs: list[tuple[str, str, str]] = []
    clusters = ir.get("clusters", {})

    for cluster_fqn, cluster in clusters.items():
        for entity_fqn, entity in cluster.get("entities", {}).items():
            refs.extend(
                _references_out_of_cluster(
                    entity_fqn, entity.get("fields", {}), cluster_fqn
                )
            )

        agg = cluster.get("aggregate", {})
        refs.extend(
            _references_out_of_cluster(cluster_fqn, agg.get("fields", {}), cluster_fqn)
        )

    return sorted(refs)


def generate_cluster_diagram(
    ir: dict[str, Any],
    *,
    cluster_fqn: str = "",
) -> str:
    """Generate a Mermaid ``classDiagram`` of the IR's aggregate clusters.

    Each aggregate, entity and value object becomes a class with its fields and
    invariants. A diagram of every cluster also draws the reference fields that
    point to another aggregate. A non-empty ``cluster_fqn`` draws only that
    aggregate's cluster, and an unknown one gives an empty diagram.
    """
    ir = resolve_shared_types(ir)
    clusters = ir.get("clusters", {})
    if not clusters:
        return "classDiagram"

    lines: list[str] = ["classDiagram"]

    if cluster_fqn:
        cluster = clusters.get(cluster_fqn)
        if cluster is None:
            return "classDiagram"
        lines.extend(_render_cluster(cluster_fqn, cluster))
    else:
        for cfqn, cluster in sorted(clusters.items()):
            lines.extend(_render_cluster(cfqn, cluster))

        for source_fqn, target_fqn, fname in _collect_cross_references(ir):
            src_sid = sanitize_mermaid_id(source_fqn)
            tgt_sid = sanitize_mermaid_id(target_fqn)
            lines.append(f"    {src_sid} ..> {tgt_sid} : {mermaid_escape(fname)}")

    return "\n".join(lines)
