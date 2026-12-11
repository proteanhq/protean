"""Score a produced project's IR against the gold's with per-element partial credit.

The base score is the fraction of the gold's scored elements that the produced
project recovers. Every element has equal weight, so a missing field counts the
same as a missing aggregate. The scored categories are aggregates, fields,
commands, events, command handlers and event handlers.

Matching uses the class name, the last segment of the fully qualified name (FQN).
The gold and a context-driven project use different package names, so a match on
the FQN would score zero everywhere. A field matches on its aggregate's class name
and its own name, so renaming an aggregate loses every field under it. Matching is
exact per category. Fuzzy or semantic matching is left to a later dimension of the
eval.

Class-name matching cannot score a gold whose class names collide. A gold with
``sales.commands.CreateOrder`` and ``billing.commands.CreateOrder`` reduces both
to one signature. That undercounts the denominator. It also lets one produced
command recover two gold elements. On such a gold, :func:`score` raises
:class:`AmbiguousGoldError`.

:func:`score_boundary` adds two boundary scores that the base score does not
measure. Placement checks the owning aggregate of each recovered command, event,
handler and entity in the IR's ``clusters``. Context checks the module of each
recovered aggregate against the bounded context that the task spec declares for
it. A project
with the right element names under the wrong aggregates scores high on the base
score and low on placement.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

__all__ = [
    "AmbiguousGoldError",
    "Correctness",
    "Recovery",
    "Signature",
    "element_signatures",
    "score",
    "score_boundary",
]

# A category element is ``(category, class_name)``, and a field is ``("field",
# aggregate_name, field_name)``. String tuples compare by value and sort for a
# readable report.
Signature = tuple[str, ...]

# Command and event handlers both map to "handler", so a handler of either kind
# counts as recovered.
_SCORED_CATEGORIES = {
    "AGGREGATE": "aggregate",
    "COMMAND": "command",
    "EVENT": "event",
    "COMMAND_HANDLER": "handler",
    "EVENT_HANDLER": "handler",
}

# Placement skips aggregates and fields. An aggregate is its own placement. A
# field already keys on its aggregate in the base score.
_CLUSTER_ELEMENT_SECTIONS = {
    "commands": "command",
    "events": "event",
    "command_handlers": "handler",
    "event_handlers": "handler",
    "entities": "entity",
}

# The IR lists every non-internal element under ``elements``. It adds an element
# to a cluster only when the element resolves an owning aggregate. An event
# handler bound to a stream category has no owner, so it appears in the flat list
# and in no cluster.
# Placement reads the flat list to tell such an element apart from one the
# produced project never wrote.
_PLACEMENT_ELEMENT_KEYS = {
    "COMMAND": "command",
    "EVENT": "event",
    "COMMAND_HANDLER": "handler",
    "EVENT_HANDLER": "handler",
    "ENTITY": "entity",
}


class AmbiguousGoldError(ValueError):
    """The gold IR carries elements its class names cannot tell apart."""


@dataclass(frozen=True)
class Correctness:
    """Base score and the gold signatures it counts.

    ``score`` is ``len(recovered) / expected`` in ``[0, 1]``, and ``0.0`` when the
    gold carries no scored element. ``recovered`` and ``missing`` are sorted for a
    readable report. Later scoring and variance dimensions of the eval will build
    on the sorted tuples.
    """

    score: float
    recovered: tuple[Signature, ...]
    missing: tuple[Signature, ...]
    expected: int


@dataclass(frozen=True)
class Recovery:
    """Boundary scores and the signatures and aggregates they count.

    ``placement`` is ``len(placed) / placement_expected``. The denominator counts
    the gold's cluster elements (commands, events, handlers, entities) that the
    produced project recovers by class name. Placement therefore checks only the
    owning aggregate of each recovered element. An element the produced project
    wrote under no aggregate counts as misplaced.

    ``context`` is ``len(contexts_matched) / context_expected`` over the gold's
    recovered aggregates. An aggregate matches when its first module segment after
    the package equals its declared bounded context. A task with no declared
    contexts leaves the layout unscored. Each recovered aggregate then matches.

    Both scores are ``0.0`` when their denominator is zero. The tuples are sorted
    for a readable report.
    """

    placement: float
    context: float
    placed: tuple[Signature, ...]
    misplaced: tuple[Signature, ...]
    placement_expected: int
    contexts_matched: tuple[str, ...]
    contexts_mismatched: tuple[str, ...]
    context_expected: int


def _class_name(fqn: str) -> str:
    return fqn.rsplit(".", 1)[-1]


def _signature_sources(ir: dict[str, Any]) -> dict[Signature, set[str]]:
    """Map each signature in *ir* to the IR elements that produce it.

    A category element's source is its FQN. A field's source is its cluster key (the
    aggregate's FQN) plus the field name. Two sources under one signature mark
    elements that class-name matching cannot tell apart. :func:`score` rejects such
    a gold.
    """
    if not isinstance(ir, dict):
        return {}
    sources: dict[Signature, set[str]] = defaultdict(set)
    elements = ir.get("elements")
    if isinstance(elements, dict):
        _add_element_sources(sources, elements)
    clusters = ir.get("clusters")
    if isinstance(clusters, dict):
        _add_field_sources(sources, clusters)
    return dict(sources)


def _add_element_sources(
    sources: dict[Signature, set[str]], elements: dict[str, Any]
) -> None:
    for ir_key, category in _SCORED_CATEGORIES.items():
        for fqn in elements.get(ir_key) or []:
            if isinstance(fqn, str):
                sources[(category, _class_name(fqn))].add(fqn)


def _add_field_sources(
    sources: dict[Signature, set[str]], clusters: dict[str, Any]
) -> None:
    for cluster_key, cluster in clusters.items():
        named_fields = _aggregate_fields(cluster)
        if named_fields is None:
            continue
        aggregate_name, fields = named_fields
        for field_name in fields:
            sources[("field", aggregate_name, str(field_name))].add(
                f"{cluster_key}.{field_name}"
            )


def _aggregate_fields(cluster: Any) -> tuple[str, dict[str, Any]] | None:
    """Return a cluster's aggregate name and fields, or ``None`` when malformed."""
    if not isinstance(cluster, dict):
        return None
    aggregate = cluster.get("aggregate")
    if not isinstance(aggregate, dict):
        return None
    fields = aggregate.get("fields")
    if not isinstance(fields, dict):
        return None
    aggregate_name = aggregate.get("name") or _class_name(str(aggregate.get("fqn", "")))
    if not aggregate_name:
        # Without a name or an fqn, the fields of two such aggregates would collide
        # under the empty string. Real IR always carries a name, so this guards
        # only malformed input.
        return None
    return str(aggregate_name), fields


def element_signatures(ir: dict[str, Any]) -> set[Signature]:
    """Return the scored elements of *ir* as signatures.

    :func:`tests.eval.ir_probe.build_ir` returns ``{}`` for a project with no
    readable domain. This function returns an empty set for that IR and for any
    malformed IR. A signature holds only class and field names, never a volatile key
    such as ``checksum``, so it is the same on every run.
    """
    return set(_signature_sources(ir))


def _reject_ambiguous_gold(sources: dict[Signature, set[str]]) -> None:
    """Raise when more than one IR element backs a gold signature.

    The check skips the produced IR, where one match for the gold's one element is a
    real recovery. A collision in the gold shrinks the denominator every approach is
    scored against.
    """
    ambiguous = sorted(
        (signature, sorted(elements))
        for signature, elements in sources.items()
        if len(elements) > 1
    )
    if not ambiguous:
        return
    detail = "; ".join(
        f"{'/'.join(signature)} <- {', '.join(elements)}"
        for signature, elements in ambiguous
    )
    raise AmbiguousGoldError(
        "gold IR carries elements the rubric's class-name matching cannot tell "
        f"apart, so the denominator would undercount them: {detail}"
    )


def score(produced_ir: dict[str, Any], gold_ir: dict[str, Any]) -> Correctness:
    """Score *produced_ir* against *gold_ir* as ``recovered / expected``.

    A gold signature that the produced IR also carries is recovered, and the rest
    are missing. A gold with no scored element scores ``0.0`` with an expected
    count of zero. The gold always carries at least one aggregate, so this case
    guards only an input the gold never produces.

    Raises:
        AmbiguousGoldError: Two gold elements share a category and a class name.
            The denominator would then count fewer elements than the gold
            carries. One produced element would also recover both.
    """
    gold_sources = _signature_sources(gold_ir)
    _reject_ambiguous_gold(gold_sources)
    gold = set(gold_sources)
    produced = element_signatures(produced_ir)
    if not gold:
        return Correctness(score=0.0, recovered=(), missing=(), expected=0)
    recovered = gold & produced
    missing = gold - produced
    return Correctness(
        score=len(recovered) / len(gold),
        recovered=tuple(sorted(recovered)),
        missing=tuple(sorted(missing)),
        expected=len(gold),
    )


def _owned_clusters(ir: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Return each cluster in *ir* with its aggregate's class name.

    A cluster whose aggregate has neither a ``name`` nor an ``fqn`` is skipped, so
    two such clusters never collide under the empty string. Real IR always carries
    a name, so this guards only malformed input, as the base score's field guard
    does.
    """
    clusters = ir.get("clusters") if isinstance(ir, dict) else None
    if not isinstance(clusters, dict):
        return []
    owned: list[tuple[dict[str, Any], str]] = []
    for cluster in clusters.values():
        if not isinstance(cluster, dict):
            continue
        aggregate = cluster.get("aggregate")
        if not isinstance(aggregate, dict):
            continue
        owner = aggregate.get("name") or _class_name(str(aggregate.get("fqn", "")))
        if not owner:
            continue
        owned.append((cluster, str(owner)))
    return owned


def _member_name(member: Any, fqn: str) -> str:
    if isinstance(member, dict):
        name = member.get("name")
        if name:
            return str(name)
    return _class_name(str(fqn))


class _Placement(NamedTuple):
    """Owning aggregates and source FQNs of one placement signature.

    A gold signature is ambiguous when either set holds more than one item. Two
    owners put one element name under two aggregates. Two elements under one owner
    make the signature stand for a pair that class-name matching cannot tell apart.
    """

    owners: set[str]
    elements: set[str]


def _placement_sources(ir: dict[str, Any]) -> dict[Signature, _Placement]:
    """Map each cluster element signature in *ir* to its owners and source elements.

    In a well-formed gold each signature has one owner and one source element.
    :func:`_reject_ambiguous_placement` rejects a gold with more of either.
    """
    sources: dict[Signature, _Placement] = defaultdict(lambda: _Placement(set(), set()))
    for cluster, owner in _owned_clusters(ir):
        for section, category in _CLUSTER_ELEMENT_SECTIONS.items():
            members = cluster.get(section)
            if not isinstance(members, dict):
                continue
            for fqn, member in members.items():
                name = _member_name(member, str(fqn))
                if name:
                    placement = sources[(category, name)]
                    placement.owners.add(owner)
                    placement.elements.add(str(fqn))
    return dict(sources)


def _reject_ambiguous_placement(sources: dict[Signature, _Placement]) -> None:
    """Raise when a placement signature has more than one gold owner or source element.

    Two shapes collapse into one signature. First, one element name can appear under
    two aggregates. The gold's placement is then undefined. Second, two elements of
    one category and class name can appear under one aggregate. The denominator then
    counts one where the gold carries two. The registry and the IR builder key
    entities by FQN. Two entity FQNs that end in ``LineItem`` therefore both stay in
    the IR.

    The flat ``elements`` check in :func:`_reject_ambiguous_gold` catches both
    shapes for a scored category. Entities are not scored there, so this guard alone
    catches either shape for an entity.
    """
    ambiguous = sorted(
        ("/".join(signature), sorted(placement.owners), sorted(placement.elements))
        for signature, placement in sources.items()
        if len(placement.owners) > 1 or len(placement.elements) > 1
    )
    if not ambiguous:
        return
    detail = "; ".join(
        f"{signature} <- {', '.join(elements)} under aggregates {', '.join(owners)}"
        for signature, owners, elements in ambiguous
    )
    raise AmbiguousGoldError(
        "gold IR carries more than one cluster element of the same category and "
        "class name, so its placement is undefined and the placement denominator "
        f"would undercount it: {detail}"
    )


def _context_segment(module: str, package: str) -> str:
    """Return the first segment of *module* after *package*, its bounded context.

    The scaffold puts an aggregate under ``<package>.<context>.<kind>``, such as
    ``shop.order.aggregate``. Stripping the package lets a gold under ``sales``
    and a produced project under ``app`` match on ``order``. A *module* outside
    *package*, which is malformed input, uses its own first segment.
    """
    segments = [segment for segment in module.split(".") if segment]
    if package and segments and segments[0] == package:
        segments = segments[1:]
    return segments[0] if segments else ""


def _context_map(ir: dict[str, Any], package: str = "") -> dict[str, set[str]]:
    """Map each aggregate's class name to the bounded-context segments of its modules.

    *package* is the project's import package, which
    :func:`tests.eval.discovery.discover_import_package` takes from the discovered
    ``domain.py``. Module names alone cannot give it: ``order.aggregate`` is either
    package ``order`` with module ``aggregate``, or context ``order`` with
    ``aggregate.py`` under no package. An empty *package* means the modules have no
    package prefix. Each module's first segment is then its context.

    A produced project may carry two aggregates of one class name in two context
    modules. :func:`_reject_ambiguous_gold` refuses this in a gold only. Each class
    name therefore maps to a set. One kept segment would make the score depend on
    the order in which the IR builder emits clusters. An aggregate matches when any
    of its produced copies has the declared context. :func:`score_boundary` uses the
    same rule for placement owners.
    """
    contexts: dict[str, set[str]] = defaultdict(set)
    for cluster, owner in _owned_clusters(ir):
        module = str(cluster["aggregate"].get("module", ""))
        contexts[owner].add(_context_segment(module, package))
    return dict(contexts)


def _flat_placement_signatures(ir: dict[str, Any]) -> set[Signature]:
    elements = ir.get("elements") if isinstance(ir, dict) else None
    if not isinstance(elements, dict):
        return set()
    return {
        (category, _class_name(fqn))
        for ir_key, category in _PLACEMENT_ELEMENT_KEYS.items()
        for fqn in elements.get(ir_key) or []
        if isinstance(fqn, str)
    }


def _judge_contexts(
    produced_ir: dict[str, Any],
    gold_ir: dict[str, Any],
    contexts: Sequence[tuple[str, Sequence[str]]],
    package: str,
) -> tuple[list[str], list[str]]:
    """Split the recovered aggregates into context matches and mismatches.

    *contexts* holds the task spec's ``(context_name, aggregates)`` pairs. These
    pairs are the only source of an aggregate's expected context. The gold builder
    always puts each aggregate in its own slice module. The scorer therefore
    cannot read the expected context from the gold's module names.
    ``order_and_customer`` lists its two aggregates with no contexts. Its gold
    still puts them in ``order`` and ``customer`` modules. A check against those
    names would fail a produced project with both aggregates in one bounded
    context. The task spec permits that layout.

    A task that declares no contexts leaves its layout unscored. Every aggregate it
    recovers then matches. This rule covers ``order_and_customer`` and
    ``place_order``. The ``place_order`` gold scaffolds
    ``place_order.order.aggregate``. Its committed replay writes a root
    ``domain.py``. A task that declares contexts needs each aggregate in the context
    module named for it. An aggregate the produced project never wrote stays out of
    the denominator.

    *package* is the produced project's import package. The gold contributes only
    its aggregate names, so its own package is never read.
    """
    gold_aggregates = {owner for _, owner in _owned_clusters(gold_ir)}
    produced_context = _context_map(produced_ir, package)
    declared = {
        aggregate: context for context, members in contexts for aggregate in members
    }
    matched: list[str] = []
    mismatched: list[str] = []
    for aggregate in gold_aggregates:
        produced_segments = produced_context.get(aggregate)
        if produced_segments is None:
            continue
        expected = declared.get(aggregate)
        if expected is None or expected in produced_segments:
            matched.append(aggregate)
        else:
            mismatched.append(aggregate)
    return matched, mismatched


def score_boundary(
    produced_ir: dict[str, Any],
    gold_ir: dict[str, Any],
    *,
    contexts: Sequence[tuple[str, Sequence[str]]] = (),
    package: str = "",
) -> Recovery:
    """Score the boundaries and bounded contexts of *produced_ir* against *gold_ir*.

    :class:`Recovery` defines the placement and context scores. *contexts* is the
    task spec's :attr:`tests.eval.spec.TaskSpec.contexts`. An empty *contexts* leaves
    the layout unscored. The caller gets *package* from
    :func:`tests.eval.discovery.discover_import_package`. For a project with a root
    ``domain.py``, *package* is empty.

    Raises:
        AmbiguousGoldError: Two gold elements share a category and a class name,
            or two cluster elements reduce to one placement signature under one
            aggregate or two.
    """
    _reject_ambiguous_gold(_signature_sources(gold_ir))
    gold_placement = _placement_sources(gold_ir)
    _reject_ambiguous_placement(gold_placement)
    produced_placement = _placement_sources(produced_ir)
    produced_flat = _flat_placement_signatures(produced_ir)

    placed: list[Signature] = []
    misplaced: list[Signature] = []
    for signature, gold_element in gold_placement.items():
        produced_element = produced_placement.get(signature)
        if produced_element is None or not produced_element.owners:
            if signature in produced_flat:
                # The project wrote the element under no aggregate. That is a
                # placement failure, so the element stays in the denominator.
                misplaced.append(signature)
            continue
        gold_owner = next(iter(gold_element.owners))
        if gold_owner in produced_element.owners:
            placed.append(signature)
        else:
            misplaced.append(signature)
    placement_expected = len(placed) + len(misplaced)
    placement = len(placed) / placement_expected if placement_expected else 0.0

    matched, mismatched = _judge_contexts(produced_ir, gold_ir, contexts, package)
    context_expected = len(matched) + len(mismatched)
    context = len(matched) / context_expected if context_expected else 0.0

    return Recovery(
        placement=placement,
        context=context,
        placed=tuple(sorted(placed)),
        misplaced=tuple(sorted(misplaced)),
        placement_expected=placement_expected,
        contexts_matched=tuple(sorted(matched)),
        contexts_mismatched=tuple(sorted(mismatched)),
        context_expected=context_expected,
    )
