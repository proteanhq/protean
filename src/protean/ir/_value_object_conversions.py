"""Find the value objects a domain converts with ``from_value_object`` and compare their fields.

The rule ``VALUE_OBJECT_ENTITY_MISMATCH`` of ``protean check`` uses both halves.
:class:`ConversionFinder` reads the calls in an element's methods and names the
value object class of each argument. :func:`field_mismatches` compares the IR
field entries of the value object and the entity.
"""

from __future__ import annotations

import ast
import decimal
import inspect
import json
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple

from protean.core.entity import BaseEntity
from protean.core.value_object import BaseValueObject
from protean.ir.analysis import DefKind
from protean.ir.analysis.symbols import (
    COMPREHENSIONS,
    last_definitions,
    names_bound_by,
    names_def_use_cannot_follow,
    names_rebound_through_global,
)
from protean.ir.constants import BOUND_KEYS

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from protean.ir.analysis import (
        BehavioralView,
        ClassEntry,
        Definition,
        MethodFlow,
    )
    from protean.ir.analysis.element_index import FunctionNode
    from protean.ir.analysis.source_provider import SourceProvider
    from protean.ir.analysis.symbols import MethodScope

    type _Fields = dict[str, dict[str, Any]]

_CONVERSION_METHOD = "from_value_object"

#: The kinds of a command or event field that holds one value object.
_SINGLE_KINDS = frozenset({"value_object"})

#: The kinds of a command or event field whose iteration yields value objects.
#: Iterating a ``value_object_dict`` yields its keys.
_ITERABLE_KINDS = frozenset({"value_object_list", "value_object_set"})

#: Bindings whose ``Definition.value`` is the value the name holds. An augmented
#: assignment and a ``with`` target also carry a ``value``, and the name holds
#: the result of an operation on it.
_VALUE_BINDINGS = frozenset({DefKind.ASSIGN, DefKind.ANN_ASSIGN})

#: Field entry keys that state a field's type.
_TYPE_KEYS = (
    "kind",
    "type",
    "content_type",
    "target",
    "enum_type",
    "content_enum_type",
    "content_nullable",
    "required",
    "nullable",
)

#: ``from_value_object()`` drops a ``None`` on an identifier or unique field, so
#: a value object may declare such a field optional.
_OPTIONALITY_KEYS = frozenset({"required", "nullable"})

#: Field entry keys that mark a field the framework fills.
_FILLED_KEYS = ("auto_generated", "auto_now", "auto_now_add", "timestamp", "computed")


class Conversion(NamedTuple):
    """One ``from_value_object`` call whose entity and value object are known."""

    value_object: str
    entity: str
    method_name: str
    line: int


@dataclass(frozen=True)
class _MethodBody:
    """One method, with what resolves the names in it."""

    module: str
    node: FunctionNode
    scope: MethodScope
    flow: MethodFlow
    #: Names the class body binds. An annotation reads them before the module's.
    class_names: frozenset[str]
    #: Type parameters of the method and its class, which hide the module's names.
    type_parameters: frozenset[str]

    @cached_property
    def unfollowed_names(self) -> set[str]:
        return names_def_use_cannot_follow(self.node)


class ConversionFinder:
    """Find the ``from_value_object`` calls in the methods of a domain's elements.

    Args:
        view: The behavioral view of the domain.
        source: The parsed modules that ``view`` reads.
        ir: The domain's IR, with shared types resolved.
        classes: The registered classes that a rule may report, by FQN. An
            entity or value object of the IR outside it is never read.
    """

    def __init__(
        self,
        view: BehavioralView,
        source: SourceProvider,
        ir: Mapping[str, Any],
        classes: Mapping[str, type],
    ) -> None:
        self._view = view
        self._source = source
        self._final_names: dict[str, set[str] | None] = {}
        entities: dict[str, dict[str, Any]] = {}
        value_objects: dict[str, dict[str, Any]] = dict(ir.get("value_objects", {}))
        self._messages: dict[str, dict[str, Any]] = {}
        for agg_fqn, cluster in ir["clusters"].items():
            entities[agg_fqn] = cluster["aggregate"]
            entities.update(cluster["entities"])
            value_objects.update(cluster["value_objects"])
            self._messages.update(cluster["commands"])
            self._messages.update(cluster["events"])
        #: IR entry of each aggregate and entity that converts a value object with
        #: Protean's own ``from_value_object``, by FQN. A class that overrides the
        #: method can fill a field the value object lacks.
        self.entities = {
            fqn: entry
            for fqn, entry in entities.items()
            if fqn in classes
            and _inherits(classes[fqn], BaseEntity, _CONVERSION_METHOD)
        }
        #: IR entry of each value object, by FQN. ``from_value_object`` reads the
        #: values from ``to_dict``, so a class that overrides it is left out.
        self.value_objects = {
            fqn: entry
            for fqn, entry in value_objects.items()
            if fqn in classes and _inherits(classes[fqn], BaseValueObject, "to_dict")
        }

    def conversions_in(self, cls: type) -> Iterator[Conversion]:
        """Yield each conversion in the methods of ``cls`` that resolves.

        A call gives nothing when its receiver is no entity or aggregate of the
        IR, or its argument cannot be tied to one value object class of the IR.
        """
        entry = self._view.element_class_entry(cls)
        if entry is None:
            return
        defined = last_definitions(entry.node.body)
        for method in entry.methods:
            # The index keeps the first of two methods with one name, and Python
            # keeps the last.
            if defined.get(method.name) is not method.node:
                continue
            calls = [
                (call.node, call.node.func.value, call.location.line)
                for call in self._view.method_facts(entry.module, method.node).calls
                if call.method == _CONVERSION_METHOD
                and isinstance(call.node.func, ast.Attribute)
                and call.receiver_fqn in self.entities
            ]
            if not calls:
                continue
            body = self._body(entry, method.node)
            for call, receiver, line in calls:
                entity = self._class_in_method(body, receiver)
                value_object = self._value_object_of(body, call)
                if entity is not None and value_object in self.value_objects:
                    yield Conversion(value_object, entity, method.name, line)

    def _class_in_method(self, body: _MethodBody, node: ast.expr) -> str | None:
        """Return the FQN of the class that ``node`` names in a method body."""
        if body.scope.binds_locally(node) or _root(node) in body.type_parameters:
            return None
        if body.scope.rebinds(node):
            # An import in the method binds the name.
            return self._if_final(body.scope.resolve(node))
        return self._class_in_module(body.module, node)

    def _class_in_module(self, module: str, node: ast.expr) -> str | None:
        """Return the FQN of the class that ``node`` names at the top level of ``module``."""
        if not self._is_final(module, _root(node)):
            return None
        return self._if_final(self._view.resolve_in_module(module, node))

    def _if_final(self, fqn: str | None) -> str | None:
        """Return ``fqn`` unless its own module binds the name to something else."""
        if fqn is None:
            return None
        module, _, name = fqn.rpartition(".")
        return fqn if self._is_final(module, name) else None

    def _is_final(self, module: str, name: str | None) -> bool:
        """Return whether ``name`` keeps its last import, ``def`` or ``class`` in ``module``.

        A module with no source gives ``True``, because nothing shows a rebinding.
        """
        if module not in self._final_names:
            tree = self._source.tree(module)
            self._final_names[module] = (
                None
                if tree is None
                else set(last_definitions(tree.body))
                - names_rebound_through_global(tree)
            )
        final = self._final_names[module]
        return final is None or name in final

    def _body(self, entry: ClassEntry, node: FunctionNode) -> _MethodBody:
        return _MethodBody(
            entry.module,
            node,
            self._view.method_scope(entry.module, node),
            self._view.method_flow(entry.module, node),
            frozenset().union(*(names_bound_by(stmt) for stmt in entry.node.body)),
            frozenset(
                parameter.name
                for parameter in (*entry.node.type_params, *node.type_params)
                if isinstance(parameter, (ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple))
            ),
        )

    def _value_object_of(self, body: _MethodBody, call: ast.Call) -> str | None:
        """Return the FQN of the value object class that ``call`` converts."""
        argument = call.args[0] if call.args else None
        if isinstance(argument, ast.Name):
            return self._class_of_name(body, call, argument)
        if isinstance(argument, ast.Attribute):
            return self._class_in_message_field(body, argument, _SINGLE_KINDS)
        return self._constructed_class(body, argument)

    def _constructed_class(
        self, body: _MethodBody, node: ast.expr | None
    ) -> str | None:
        """Return the FQN of the value object that ``node`` constructs."""
        if not isinstance(node, ast.Call):
            return None
        constructed = self._class_in_method(body, node.func)
        return constructed if constructed in self.value_objects else None

    def _class_of_name(
        self, body: _MethodBody, call: ast.Call, name: ast.Name
    ) -> str | None:
        """Return the FQN of the value object class that a name argument holds."""
        generator = _binding_generator(body.node, call, name.id)
        if generator is not None:
            # An ``async for`` cannot iterate a list or set field.
            if generator.is_async or not isinstance(generator.target, ast.Name):
                return None
            return self._class_in_message_field(body, generator.iter, _ITERABLE_KINDS)
        if name.id in body.unfollowed_names:
            return None
        definitions = body.flow.reaching(name)
        loop = _loop_over(definitions)
        if loop is not None:
            return self._class_in_message_field(body, loop.iter, _ITERABLE_KINDS)
        classes = {
            self._constructed_class(body, definition.value)
            if definition.kind in _VALUE_BINDINGS
            else None
            for definition in definitions
        }
        return classes.pop() if len(classes) == 1 else None

    def _class_in_message_field(
        self, body: _MethodBody, node: ast.expr, kinds: frozenset[str]
    ) -> str | None:
        """Return the FQN of the value object class in a command or event field.

        ``node`` must be ``<parameter>.<field>``, and the field's kind one of
        ``kinds``.
        """
        if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Name):
            return None
        message = self._messages.get(self._annotated_class(body, node.value) or "")
        if message is None:
            return None
        field = message["fields"].get(node.attr, {})
        return field["target"] if field.get("kind") in kinds else None

    def _annotated_class(self, body: _MethodBody, name: ast.Name) -> str | None:
        """Return the FQN in the annotation of the parameter that ``name`` reads."""
        definitions = body.flow.reaching(name)
        if len(definitions) != 1 or name.id in body.unfollowed_names:
            return None
        parameter = definitions[0].node
        arguments = body.node.args
        # The annotation of ``*args`` or ``**kwargs`` describes each item.
        if parameter not in (
            *arguments.posonlyargs,
            *arguments.args,
            *arguments.kwonlyargs,
        ):
            return None
        annotation = parameter.annotation
        if annotation is None or _root(annotation) in (
            body.class_names | body.type_parameters
        ):
            return None
        return self._class_in_module(body.module, annotation)


def _inherits(cls: type, base: type, name: str) -> bool:
    """Return whether ``cls`` takes the attribute ``name`` from ``base`` unchanged."""
    return inspect.getattr_static(cls, name) is vars(base)[name]


def _root(node: ast.expr) -> str | None:
    """Return the name an attribute chain starts from, or ``None``."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _loop_over(definitions: tuple[Definition, ...]) -> ast.For | None:
    """Return the ``for`` loop whose whole target is the one definition."""
    if len(definitions) != 1:
        return None
    [definition] = definitions
    loop = definition.node
    if isinstance(loop, ast.For) and loop.target is definition.target:
        return loop
    return None


def _binding_generator(
    method: FunctionNode, call: ast.Call, name: str
) -> ast.comprehension | None:
    """Return the ``for`` clause that binds ``name`` at ``call``, or ``None``.

    It is the last clause that binds the name, in the innermost comprehension
    around the call that binds it. When two clauses of that comprehension bind
    the name, a call in the ``if`` of the first reads the first one's item, and
    the result is still the last clause.
    """
    for comprehension in reversed(_enclosing_comprehensions(method, call)):
        for generator in reversed(comprehension.generators):
            if any(
                isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Store)
                and node.id == name
                for node in ast.walk(generator.target)
            ):
                return generator
    return None


def _enclosing_comprehensions(
    method: FunctionNode, call: ast.Call
) -> tuple[ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp, ...]:
    """Return the comprehensions whose scope ``call`` runs in, outermost first."""
    stack: list[tuple[ast.AST, tuple[Any, ...]]] = [(stmt, ()) for stmt in method.body]
    while stack:
        node, around = stack.pop()
        if node is call:
            return around
        if isinstance(node, COMPREHENSIONS):
            first = node.generators[0]
            # The outermost iterable runs outside the comprehension's scope.
            stack.append((first.iter, around))
            children = [*ast.iter_child_nodes(node), first.target, *first.ifs]
            inner = (*around, node)
            stack.extend((child, inner) for child in children if child is not first)
        else:
            stack.extend((child, around) for child in ast.iter_child_nodes(node))
    return ()


def field_mismatches(
    value_object: _Fields, entity: _Fields, parent: str | None
) -> dict[str, dict[str, tuple[Any, Any]] | None]:
    """Return the entity fields that the value object lacks or declares differently.

    The result is in field-name order. A value of ``None`` marks a missing field.
    Otherwise the value maps each differing key to the value object's value and
    the entity's value.

    An ``auto`` field and a field with one of ``_FILLED_KEYS`` are left out. So
    is a ``reference`` to ``parent``, the FQN of the class the entity is
    ``part_of``.
    """
    found: dict[str, dict[str, tuple[Any, Any]] | None] = {}
    for name, expected in sorted(entity.items()):
        if _is_skipped(expected, parent):
            continue
        declared = value_object.get(name)
        if declared is None:
            found[name] = None
            continue
        differences = _differences(declared, expected)
        if differences:
            found[name] = differences
    return found


def _is_skipped(entry: dict[str, Any], parent: str | None) -> bool:
    if entry["kind"] == "auto" or any(key in entry for key in _FILLED_KEYS):
        return True
    return bool(entry["kind"] == "reference" and entry["target"] == parent)


def _differences(
    declared: dict[str, Any], expected: dict[str, Any]
) -> dict[str, tuple[Any, Any]]:
    ignored: frozenset[str] = frozenset()
    if "identifier" in expected or "unique" in expected:
        ignored = _OPTIONALITY_KEYS
    elif "computed" in declared:
        # A ``@computed`` field always has a value, and its entry has no ``required``.
        ignored = frozenset({"required"})
    pairs = {
        key: (declared.get(key), expected.get(key))
        for key in (*_TYPE_KEYS, *BOUND_KEYS)
        if key not in ignored
    }
    return {
        key: (ours, theirs)
        for key, (ours, theirs) in pairs.items()
        if ours != theirs and not (key in BOUND_KEYS and _same_number(ours, theirs))
    }


def _same_number(first: Any, second: Any) -> bool:
    """Return whether two bounds are one number.

    The IR writes a bound of a Decimal field as the author gave it, so ``0``,
    ``"0"`` and ``"0.00"`` are one limit.
    """
    try:
        numbers = [decimal.Decimal(str(bound)) for bound in (first, second)]
    except decimal.InvalidOperation:
        # One side has no bound, or its text is no number.
        return False
    return numbers[0] == numbers[1]


def describe_differences(
    differences: Mapping[str, tuple[Any, Any]], value_object: str, entity: str
) -> str:
    """Return the text that names each differing key with both values."""
    return "; ".join(
        f"`{key}` is {_shown(ours)} on `{value_object}` and "
        f"{_shown(theirs)} on `{entity}`"
        for key, (ours, theirs) in differences.items()
    )


def _shown(value: Any) -> str:
    if value is None:
        return "not set"
    return f"`{json.dumps(value, ensure_ascii=False, default=str)}`"
