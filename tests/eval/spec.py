"""Per-task ``spec.json``, the recipe the gold builder scaffolds a gold project from."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from protean.scaffold.slice_generator import split_words
from tests.eval.transcript import TASK_FILE, TASKS_DIRNAME

__all__ = ["SPEC_FILE", "TaskSpec", "list_task_specs", "read_spec"]

SPEC_FILE = "spec.json"


@dataclass(frozen=True)
class TaskSpec:
    """Recipe for a task's gold project: one ``protean add aggregate`` per aggregate.

    ``project_name`` is the package the gold project scaffolds under.
    ``aggregates`` and ``contexts`` hold the class names the scaffold emits. A
    spec alias such as ``orderItem`` reads back as ``OrderItem``.

    A multi-context task declares ``contexts`` as
    ``(context_name, aggregate_class_names)`` pairs. ``aggregates`` always holds
    every aggregate of ``contexts`` in declaration order. The gold builder reads
    only ``aggregates``. A flat spec has empty ``contexts`` and declares no
    context. The scaffold still puts each of its aggregates in its own context
    module.
    """

    task_id: str
    project_name: str
    aggregates: tuple[str, ...]
    contexts: tuple[tuple[str, tuple[str, ...]], ...] = ()


def _class_name(aggregate: str) -> str:
    """Return the class name ``protean add aggregate`` emits for *aggregate*.

    The scaffold builds ``Order`` from ``order``. It builds ``OrderItem`` from
    both ``orderItem`` and ``order_item``. The scorer looks up a declared
    context by the class name in the gold IR. With the raw alias in the spec,
    the scorer would find no declaration for ``Order`` and leave the task's
    layout unscored.
    """
    return "".join(word[:1].upper() + word[1:] for word in split_words(aggregate))


def _slug(aggregate: str) -> str:
    """Return the slice module ``protean add aggregate`` builds for *aggregate*.

    ``OrderItem`` gets ``order_item``.
    """
    return "_".join(word.lower() for word in split_words(aggregate))


def _read_contexts(
    task_id: str, contexts_data: object
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return the ``(context, aggregate classes)`` pairs of a ``contexts`` object.

    Each check raises ``ValueError`` at read time. The gold builder then never
    scaffolds contexts the spec did not declare.

    - ``contexts`` must be a JSON object. A falsey value such as ``[]``, ``""``
      or ``null`` is a malformed spec. ``read_spec`` branches on the key, so a
      written ``null`` reaches this check.
    - Each context names a list of non-empty strings. A bare string such as
      ``{"sales": "Order"}`` would iterate into one-character aggregate names.
    - Each context names exactly one aggregate, whose slug is the context name.
      The gold builder runs only ``protean add aggregate <Name>``, which puts
      each aggregate in its own slice module. A context that declares
      ``["Order", "Cart"]`` would build as the two contexts ``order`` and
      ``cart``.

    The slug comes from the class name, because the gold builder scaffolds from
    the class name. The raw spec text can slug differently: ``aB`` slugs to
    ``a_b``, and its class ``AB`` slugs to ``ab``. A check on the raw text would
    accept ``{"a_b": ["aB"]}`` and then build the context ``ab``.
    """
    if not isinstance(contexts_data, dict):
        raise ValueError(f"spec for task {task_id!r} has a non-object contexts field")
    contexts: list[tuple[str, tuple[str, ...]]] = []
    for name, members in contexts_data.items():
        context = str(name)
        if not isinstance(members, list) or not all(
            isinstance(member, str) and member for member in members
        ):
            raise ValueError(
                f"spec for task {task_id!r} declares context {context!r} as "
                f"{members!r}; a context must name a list of aggregate names"
            )
        classes = [_class_name(member) for member in members]
        slugs = [_slug(name) for name in classes]
        if slugs != [context]:
            built = ", ".join(slugs) or "nothing"
            raise ValueError(
                f"spec for task {task_id!r} declares context {context!r} with "
                f"aggregates {list(members)!r}, which the gold builds as {built}: "
                "`protean add aggregate` puts every aggregate in its own slice "
                "module, named after the class it emits, so a context must name "
                "the one aggregate whose class slugs to the context name"
            )
        contexts.append((context, tuple(classes)))
    return tuple(contexts)


def _eval_root() -> Path:
    return Path(__file__).resolve().parent


def _read_aggregates(
    task_id: str, data: dict[str, Any]
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], tuple[str, ...]]:
    """Return the spec's contexts and aggregates from either form.

    A spec with the flat ``aggregates`` list gets empty contexts.
    """
    # A written ``"contexts": null`` is a malformed field for
    # :func:`_read_contexts` to reject. Only a missing key falls back to the
    # flat ``aggregates`` list.
    if "contexts" not in data:
        return (), tuple(
            _class_name(aggregate) if isinstance(aggregate, str) else aggregate
            for aggregate in data.get("aggregates") or ()
        )
    contexts = _read_contexts(task_id, data["contexts"])
    # The contexts check runs first. A spec that is both malformed and
    # contradictory then reports as malformed.
    if "aggregates" in data:
        raise ValueError(
            f"spec for task {task_id!r} names both contexts and aggregates; "
            "the two are alternative forms of the same list, so a spec must "
            "use one or the other"
        )
    return contexts, tuple(
        aggregate for _, members in contexts for aggregate in members
    )


def read_spec(task_id: str, *, root: Path | None = None) -> TaskSpec:
    """Load the :class:`TaskSpec` of task *task_id* from its ``spec.json``.

    This function rejects a spec at read time when the gold builder cannot
    scaffold it as declared.

    Raises:
        FileNotFoundError: The task has no spec.
        ValueError: The spec has no ``project_name``, names no aggregate, names
            both ``contexts`` and ``aggregates``, or declares a ``contexts``
            grouping the gold builder cannot build.
    """
    base = root if root is not None else _eval_root()
    path = base / TASKS_DIRNAME / task_id / SPEC_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    project_name = data.get("project_name")
    if not project_name:
        raise ValueError(f"spec for task {task_id!r} has no project_name")

    contexts, aggregates = _read_aggregates(task_id, data)
    if not aggregates:
        raise ValueError(f"spec for task {task_id!r} names no aggregates")
    return TaskSpec(
        task_id=task_id,
        project_name=project_name,
        aggregates=aggregates,
        contexts=contexts,
    )


def list_task_specs(*, root: Path | None = None) -> list[str]:
    """Return the sorted ids of tasks that have both a ``task.md`` and a ``spec.json``.

    A new task needs only these two files and no harness edit.
    """
    base = root if root is not None else _eval_root()
    tasks_dir = base / TASKS_DIRNAME
    if not tasks_dir.is_dir():
        return []
    ids = [
        entry.name
        for entry in tasks_dir.iterdir()
        if entry.is_dir()
        and (entry / TASK_FILE).is_file()
        and (entry / SPEC_FILE).is_file()
    ]
    return sorted(ids)
