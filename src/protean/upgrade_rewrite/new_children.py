"""Answer whether the argument of an ``add_<field>`` call is a child that no list holds yet."""

from __future__ import annotations

import ast

from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.receivers import NameBinding, ReceiverTracer
from protean.upgrade_rewrite.scope import FUNCTIONS

_LOOPS = (
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
_DISPLAYS = (ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Starred, ast.keyword)
_LIST_CHANGES = {"append", "extend", "insert"}


class NewChildren:
    """Trace the arguments of the ``add_<field>`` calls of one module."""

    def __init__(self, tracer: ReceiverTracer) -> None:
        self.tracer = tracer
        self.classes = tracer.classes
        self.source = tracer.module.source

    def why_not_all(self, children: ast.List, target: ClassRef | None) -> str | None:
        """Return why an element of ``children`` is not a new child, or ``None`` when each one is."""
        names = [each.id for each in children.elts if isinstance(each, ast.Name)]
        repeated = next((name for name in names if names.count(name) > 1), None)
        if repeated is not None:
            return f"the list holds `{repeated}` more than once, and `extend` refuses a child already in the list."
        reasons = (self.why_not(each, target) for each in children.elts)
        return next((reason for reason in reasons if reason is not None), None)

    def why_not(self, argument: ast.expr, target: ClassRef | None) -> str | None:
        """Return why ``argument`` is not a new ``target``, or ``None`` when it is."""
        if self._builds(argument, target):
            return None
        text = ast.unparse(argument)
        unknown = f"the source does not show that `{text}` is a new child."
        if not isinstance(argument, ast.Name):
            return unknown
        bindings = self.tracer.bindings(argument)
        if not bindings or not all(
            self._builds(each.value, target) for each in bindings
        ):
            return unknown
        used = self.source.start(argument)
        before = [b for b in bindings if self.source.start(b.node) < used]
        if not before:
            return unknown
        return self._why_held(argument, before)

    def _builds(self, expression: ast.expr | None, target: ClassRef | None) -> bool:
        """Return whether ``expression`` calls the constructor of ``target`` or of its subclass."""
        built = self.tracer.constructed(expression)
        if built is None or target is None:
            return False
        return target in {built, *self.classes.ancestors(built)}

    def _why_held(self, name: ast.Name, before: list[NameBinding]) -> str | None:
        """Return why a list can already hold the child that ``name`` stands for."""
        last = before[-1]
        always = self._always_runs(last, name)
        loops = self._loops(name)
        if loops and not (always and self._loops(last.node)[-len(loops) :] == loops):
            return f"the loop can add `{name.id}` more than once, and `append` refuses a child already in the list."
        since = self.source.start((last if always else before[0]).node)
        if self._handed_over(name, since):
            return f"earlier code already puts `{name.id}` in a list or passes it on, and `append` refuses a child already in the list."
        return None

    def _always_runs(self, binding: NameBinding, name: ast.Name) -> bool:
        """Return whether ``binding`` runs each time before ``name`` is read."""
        bound = self.tracer.statement(binding.node)
        block = self._block(bound)
        node: ast.AST | None = name
        while node is not None:
            if any(node is each for each in block):
                return True
            node = self.source.parents.get(node)
        return False

    def _block(self, statement: ast.stmt) -> list[ast.stmt]:
        """Return the statement list that holds ``statement``."""
        parent = self.source.parents[statement]
        blocks = [value for _name, value in ast.iter_fields(parent)]
        return next(
            block
            for block in blocks
            if isinstance(block, list) and any(each is statement for each in block)
        )

    def _loops(self, node: ast.AST) -> list[ast.AST]:
        """Return each loop around ``node`` in its function, innermost first."""
        found: list[ast.AST] = []
        current = self.source.parents.get(node)
        while current is not None and not isinstance(current, FUNCTIONS):
            if isinstance(current, _LOOPS):
                found.append(current)
            current = self.source.parents.get(current)
        return found

    def _handed_over(self, name: ast.Name, since: int) -> bool:
        """Return whether code between ``since`` and ``name`` can put the child in a list."""
        home = self.tracer.home(name)
        assert home is not None
        return any(
            isinstance(node, ast.Name)
            and node.id == name.id
            and isinstance(node.ctx, ast.Load)
            and since < self.source.start(node) < self.source.start(name)
            and self._keeps(node)
            for node in ast.walk(home)
        )

    def _keeps(self, use: ast.Name) -> bool:
        """Return whether the expression around ``use`` stores the child or builds an object with it."""
        node: ast.AST = self.source.parents[use]
        held: ast.AST = use
        while isinstance(node, _DISPLAYS):
            held, node = node, self.source.parents[node]
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            return held is node.value
        if not isinstance(node, ast.Call) or held is node.func:
            return False
        if isinstance(node.func, ast.Attribute) and (
            node.func.attr.startswith("add_") or node.func.attr in _LIST_CHANGES
        ):
            return True
        return self.tracer.constructed(node) is not None
