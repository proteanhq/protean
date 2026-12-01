"""Generator for the versioned ``llms.txt`` context pack for LLM agents.

The pack follows the llms.txt convention (https://llmstxt.org).
"""

from __future__ import annotations

from typing import Any

from protean.ir.generators.base import short_name

_DOCS_BASE = "https://docs.proteanhq.com"

_SUMMARY = (
    "Protean is a Python framework for building domain-driven, event-native "
    "applications that can evolve without a rewrite."
)

# Each path is a mkdocs directory URL on the docs site.
_CORE_DOCS: tuple[tuple[str, str], ...] = (
    ("Aggregate clusters", "guides/domain-definition/aggregates/"),
    ("Events", "guides/domain-definition/events/"),
    ("Commands and command handlers", "guides/change-state/command-handlers/"),
    ("Event handlers", "guides/consume-state/event-handlers/"),
    ("Projections", "guides/consume-state/projections/"),
    ("Event evolution", "guides/evolving-events/"),
)


def _framework_layer(version: str) -> list[str]:
    lines: list[str] = [
        f"# Protean {version}",
        "",
        f"> {_SUMMARY}",
        "",
        "## Core documentation",
        "",
    ]
    for label, path in _CORE_DOCS:
        lines.append(f"- [{label}]({_DOCS_BASE}/{path})")
    return lines


def _handler_names(cluster: dict[str, Any]) -> list[str]:
    """Return the sorted short names of a cluster's command and event handlers."""
    names: set[str] = set()
    for section in ("command_handlers", "event_handlers"):
        for fqn in cluster.get(section, {}):
            names.add(short_name(fqn))
    return sorted(names)


def _cluster_lines(cluster_fqn: str, cluster: dict[str, Any]) -> list[str]:
    """Render one aggregate cluster's aggregate, commands, events, and handlers."""
    aggregate = cluster.get("aggregate", {})
    agg_name = aggregate.get("name") or short_name(cluster_fqn)

    lines = [f"- **{agg_name}** (`{cluster_fqn}`)"]

    commands = sorted(short_name(fqn) for fqn in cluster.get("commands", {}))
    if commands:
        lines.append(f"  - Commands: {', '.join(commands)}")

    events = sorted(short_name(fqn) for fqn in cluster.get("events", {}))
    if events:
        lines.append(f"  - Events: {', '.join(events)}")

    handlers = _handler_names(cluster)
    if handlers:
        lines.append(f"  - Handlers: {', '.join(handlers)}")

    return lines


def _project_overlay(ir_data: dict[str, Any]) -> list[str]:
    domain_name = ir_data.get("domain", {}).get("name", "")
    heading = f"Project: {domain_name}" if domain_name else "Project"

    lines: list[str] = ["", f"## {heading}", ""]

    clusters = ir_data.get("clusters", {})
    lines.append("### Aggregate clusters")
    lines.append("")
    if clusters:
        for cfqn in sorted(clusters):
            lines.extend(_cluster_lines(cfqn, clusters[cfqn]))
    else:
        lines.append("_No aggregate clusters._")

    projections = ir_data.get("projections", {})
    if projections:
        lines.append("")
        lines.append("### Projections")
        lines.append("")
        for pfqn in sorted(projections):
            proj = projections[pfqn].get("projection", {})
            name = proj.get("name") or short_name(pfqn)
            lines.append(f"- **{name}** (`{pfqn}`)")

    return lines


def generate_llms_txt(ir_data: dict[str, Any] | None, *, version: str) -> str:
    """Build the versioned ``llms.txt`` context pack.

    The framework layer is always present. It holds an H1 naming Protean and
    ``version``, a one-line summary blockquote, and a "Core documentation" section of
    links to the docs site. When ``ir_data`` is not ``None``, a project overlay follows.
    The overlay lists the project's aggregate clusters with their commands, events and
    handlers. It also lists the project's projections. An LLM agent that reads the pack
    then sees the project's shape beside the framework docs. An empty dict still renders
    the overlay, with its empty-section marker.

    The same input always gives byte-identical output. The overlay sorts every
    element. It ignores the IR fields ``generated_at`` and ``checksum``, because both
    values depend on a timestamp.

    Args:
        ir_data: The full IR dict, or ``None`` for the framework layer alone.
        version: The Protean version to stamp into the title.
    """
    lines = _framework_layer(version)
    if ir_data is not None:
        lines.extend(_project_overlay(ir_data))
    return "\n".join(lines) + "\n"
