"""Text preview of a scaffold change plan, which reads and writes no files."""

from __future__ import annotations

import json

from protean.scaffold.change_plan import (
    OWNERSHIP_GENERATED,
    OWNERSHIP_HAND_OWNED,
    ChangePlan,
    ConfigOperation,
    CreateFileOperation,
    EditFileOperation,
    Operation,
)

__all__ = ["render_preview"]

# A re-run of ``add`` refreshes a generated file and leaves a hand-owned file
# alone (ADR-0035). ``CreateFileOperation`` rejects any other ownership value,
# so the lookup needs no fallback.
_OWNERSHIP_LABELS = {
    OWNERSHIP_GENERATED: "generated",
    OWNERSHIP_HAND_OWNED: "hand-owned",
}


def render_preview(plan: ChangePlan) -> str:
    """Return the plan as a text summary with one block per operation, in plan order.

    The function opens, stats and creates no files. An empty plan gives a single
    ``(no operations)`` line.

    A create block shows a header and the file content. An edit block shows the
    unified diff. A config block shows ``key.path = value  (set|merge)``.
    """
    lines: list[str] = ["Change plan"]
    if plan.description is not None:
        lines.append(f"  {plan.description}")

    if not plan.operations:
        lines.append("")
        lines.append("(no operations)")
        return "\n".join(lines)

    for index, operation in enumerate(plan.operations, start=1):
        lines.append("")
        lines.extend(_render_operation(index, operation))

    return "\n".join(lines)


def _render_operation(index: int, operation: Operation) -> list[str]:
    if isinstance(operation, CreateFileOperation):
        return _render_create(index, operation)
    if isinstance(operation, EditFileOperation):
        return _render_edit(index, operation)
    # Mypy narrows the rest of the closed union to ``ConfigOperation``. A new
    # variant fails the type check until it gets its own branch.
    return _render_config(index, operation)


def _render_create(index: int, operation: CreateFileOperation) -> list[str]:
    body = [f"    {line}" for line in operation.content.splitlines()]
    label = _OWNERSHIP_LABELS[operation.ownership]
    header = f"{index}. create {operation.path}  ({len(body)} lines, {label})"
    return [header, *body]


def _render_edit(index: int, operation: EditFileOperation) -> list[str]:
    header = f"{index}. edit {operation.path}"
    body = [f"    {line}" for line in operation.diff.splitlines()]
    return [header, *body]


def _render_config(index: int, operation: ConfigOperation) -> list[str]:
    key = ".".join(operation.key_path)
    # Users diff previews. Sorted keys give a dict value the same text whatever
    # order its producer used.
    value = json.dumps(operation.value, sort_keys=True)
    return [f"{index}. config {key} = {value}  ({operation.operation})"]
