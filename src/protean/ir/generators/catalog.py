"""Event and command catalogs built from the IR.

:func:`generate_catalog` writes a Markdown catalog for people to read.
:func:`build_event_catalog` returns the data that ``protean events catalog`` shows,
with the evolution details of each event.
"""

from __future__ import annotations

from typing import Any

from protean.ir.generators.base import field_type_label, short_name
from protean.ir.shared_types import resolve_shared_types


def _constraints_summary(field: dict[str, Any]) -> str:
    parts: list[str] = []
    if field.get("identifier"):
        parts.append("identifier")
    if field.get("unique") and not field.get("identifier"):
        parts.append("unique")
    if field.get("max_length") is not None:
        parts.append(f"max_length={field['max_length']}")
    if field.get("min_length") is not None:
        parts.append(f"min_length={field['min_length']}")
    if field.get("max_value") is not None:
        parts.append(f"max_value={field['max_value']}")
    if field.get("min_value") is not None:
        parts.append(f"min_value={field['min_value']}")
    if field.get("less_than") is not None:
        parts.append(f"less_than={field['less_than']}")
    if field.get("greater_than") is not None:
        parts.append(f"greater_than={field['greater_than']}")
    if field.get("pattern") is not None:
        parts.append(f"pattern={field['pattern']}")
    if field.get("choices"):
        parts.append(f"choices={field['choices']}")
    return ", ".join(parts) if parts else "\u2014"


def _render_field_table(fields: dict[str, dict[str, Any]]) -> list[str]:
    if not fields:
        return ["_No fields._", ""]

    lines: list[str] = [
        "| Field | Type | Required | Constraints |",
        "|-------|------|----------|-------------|",
    ]
    for fname, fspec in sorted(fields.items()):
        ftype = field_type_label(fspec)
        required = "Yes" if fspec.get("required") else "No"
        # A ``|`` in a pattern or a choice would end the Markdown table cell.
        constraints = _constraints_summary(fspec).replace("|", "\\|")
        lines.append(f"| {fname} | {ftype} | {required} | {constraints} |")
    lines.append("")
    return lines


def _render_event(fqn: str, event: dict[str, Any]) -> list[str]:
    name = short_name(fqn)
    type_str = event.get("__type__", "\u2014")
    version = event.get("__version__", "\u2014")
    published = "Yes" if event.get("published") else "No"
    is_fact = "Yes" if event.get("is_fact_event") else "No"

    lines: list[str] = [
        f"#### {name}",
        "",
        f"- **Type**: `{type_str}`",
        f"- **Version**: {version}",
        f"- **Published**: {published}",
        f"- **Fact Event**: {is_fact}",
        "",
    ]
    lines.extend(_render_field_table(event.get("fields", {})))
    return lines


def _render_command(fqn: str, command: dict[str, Any]) -> list[str]:
    name = short_name(fqn)
    type_str = command.get("__type__", "\u2014")
    version = command.get("__version__", "\u2014")

    lines: list[str] = [
        f"#### {name}",
        "",
        f"- **Type**: `{type_str}`",
        f"- **Version**: {version}",
        "",
    ]
    lines.extend(_render_field_table(command.get("fields", {})))
    return lines


def _render_cluster_section(cluster_fqn: str, cluster: dict[str, Any]) -> list[str]:
    agg_name = short_name(cluster_fqn)
    lines: list[str] = [
        f"## {agg_name} (`{cluster_fqn}`)",
        "",
    ]

    events = cluster.get("events", {})
    if events:
        lines.append("### Events")
        lines.append("")
        for evt_fqn, evt in sorted(events.items()):
            lines.extend(_render_event(evt_fqn, evt))

    commands = cluster.get("commands", {})
    if commands:
        lines.append("### Commands")
        lines.append("")
        for cmd_fqn, cmd in sorted(commands.items()):
            lines.extend(_render_command(cmd_fqn, cmd))

    return lines


def _render_contract_summary(ir: dict[str, Any]) -> list[str]:
    contracts = ir.get("contracts", {}).get("events", [])
    if not contracts:
        return []

    lines: list[str] = [
        "---",
        "",
        "## Published Event Contracts",
        "",
        "| Event | Type | Version |",
        "|-------|------|---------|",
    ]
    for contract in sorted(contracts, key=lambda c: c.get("fqn", "")):
        name = short_name(contract.get("fqn", ""))
        type_str = contract.get("type", "\u2014")
        version = contract.get("version", "\u2014")
        lines.append(f"| {name} | `{type_str}` | {version} |")
    lines.append("")
    return lines


def generate_catalog(ir: dict[str, Any]) -> str:
    """Generate a Markdown catalog of every event and command in the IR.

    The catalog has one section per aggregate cluster. Each event shows its type
    string, version, published and fact-event flags, and a table of its fields with
    their type, whether each is required, and their constraints. A command shows
    the same without the two flags. A closing section lists the published event
    contracts.
    """
    ir = resolve_shared_types(ir)
    clusters = ir.get("clusters", {})
    if not clusters:
        return "# Event & Command Catalog\n\n_No clusters found._\n"

    lines: list[str] = ["# Event & Command Catalog", ""]

    for cfqn, cluster in sorted(clusters.items()):
        lines.extend(_render_cluster_section(cfqn, cluster))

    lines.extend(_render_contract_summary(ir))

    return "\n".join(lines)


def _consumers_by_type(ir: dict[str, Any]) -> dict[str, set[str]]:
    """Map each event type string to the names of the elements that handle it.

    Each ``handlers`` map is keyed by the versioned event type string
    (``Domain.Event.vN``). A process manager's
    handler values are dicts, so only the keys are read.
    """
    consumers: dict[str, set[str]] = {}

    def _collect(element: dict[str, Any]) -> None:
        name = element.get("name")
        if not name:
            return
        for type_str in element.get("handlers", {}):
            consumers.setdefault(type_str, set()).add(name)

    for cluster in ir.get("clusters", {}).values():
        for handler in cluster.get("event_handlers", {}).values():
            _collect(handler)
    for projection in ir.get("projections", {}).values():
        for projector in projection.get("projectors", {}).values():
            _collect(projector)
    for pm in ir.get("flows", {}).get("process_managers", {}).values():
        _collect(pm)

    return consumers


def build_event_catalog(ir: dict[str, Any]) -> list[dict[str, Any]]:
    """List every event in the IR's clusters with its evolution details.

    Each entry carries the event's name, FQN, aggregate, type string, version,
    published and fact-event flags, deprecation and supersession status,
    fields, its upcaster chain, and the event handlers, projectors and process
    managers that consume it. The upcaster chain is matched by the event's
    bare name, and consumers by its exact ``__type__`` string.

    Args:
        ir: The full IR dict, as built by ``IRBuilder.build()``.

    Returns:
        One dict per event, sorted by aggregate FQN, then type string.
    """
    ir = resolve_shared_types(ir)
    consumers_by_type = _consumers_by_type(ir)
    upcasters = ir.get("upcasters", {})

    entries: list[dict[str, Any]] = []
    for cluster in ir.get("clusters", {}).values():
        for evt_fqn, event in cluster.get("events", {}).items():
            name = event.get("name") or short_name(evt_fqn)
            type_str = event.get("__type__", "")
            entries.append(
                {
                    "name": name,
                    "fqn": evt_fqn,
                    "aggregate": event.get("part_of", ""),
                    "type": type_str,
                    "version": event.get("__version__", 1),
                    "published": bool(event.get("published", False)),
                    "is_fact_event": bool(event.get("is_fact_event", False)),
                    "deprecated": event.get("deprecated"),
                    "superseded_by": event.get("superseded_by"),
                    "upcasters": upcasters.get(name, []),
                    "consumers": sorted(consumers_by_type.get(type_str, set())),
                    "fields": event.get("fields", {}),
                }
            )

    entries.sort(key=lambda e: (e["aggregate"], e["type"]))
    return entries
