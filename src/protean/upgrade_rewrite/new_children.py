"""Answer whether the argument of an ``add_<field>`` call is a child that no list holds yet."""

from __future__ import annotations

import ast
from collections.abc import Iterator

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
# The expressions that pass the child on to the code around them.
_HOLDERS = (ast.List, ast.Tuple, ast.Dict, ast.BoolOp, ast.IfExp)
# The code that reads a value inside it and gives it to nothing else.
_READING = (
    ast.Compare,
    ast.If,
    ast.While,
    ast.Assert,
    ast.Expr,
    ast.FormattedValue,
    ast.match_case,
)
# The builtins whose result cannot be, or hold, one of their arguments.
_READERS = {
    "bool",
    "hasattr",
    "hash",
    "id",
    "isinstance",
    "len",
    "print",
    "repr",
    "str",
    "type",
}


class NewChildren:
    """Trace the arguments of the ``add_<field>`` calls of one module."""

    def __init__(self, tracer: ReceiverTracer) -> None:
        self.tracer = tracer
        self.classes = tracer.classes
        self.source = tracer.module.source

    def why_not_all(
        self, children: ast.List, target: ClassRef | None, owner: ast.expr
    ) -> str | None:
        """Return why ``extend`` can refuse ``children``, or ``None`` when each one is new."""
        names = [each.id for each in children.elts if isinstance(each, ast.Name)]
        repeated = next((name for name in names if names.count(name) > 1), None)
        if repeated is not None:
            return f"the list holds `{repeated}` more than once, and `extend` refuses a child already in the list."
        reasons = (self.why_not(each, target, owner) for each in children.elts)
        return next((reason for reason in reasons if reason is not None), None)

    def why_not(
        self, argument: ast.expr, target: ClassRef | None, owner: ast.expr
    ) -> str | None:
        """Return why ``argument`` is not a new ``target``, or ``None`` when it is.

        ``owner`` is the expression whose child list the call adds to.
        """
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
        return self._why_held(argument, before, owner)

    def _builds(self, expression: ast.expr | None, target: ClassRef | None) -> bool:
        """Return whether ``expression`` calls the constructor of ``target`` or of its subclass."""
        built = self.tracer.constructed(expression)
        if built is None or target is None:
            return False
        return target in {built, *self.classes.ancestors(built)}

    def _why_held(
        self, name: ast.Name, before: list[NameBinding], owner: ast.expr
    ) -> str | None:
        """Return why a list can already hold the child that ``name`` stands for."""
        last = before[-1]
        always = self._always_runs(last, name)
        loops = self._loops(name)
        if loops and not (always and self._loops(last.node)[-len(loops) :] == loops):
            return f"the loop can add `{name.id}` more than once, and `append` refuses a child already in the list."
        since = self.source.start((last if always else before[0]).node)
        uses: list[ast.Name | ast.NamedExpr] = [
            *self._walruses(before),
            *self._reads(name, since),
        ]
        if any(map(self._named_twice, before)) or not all(map(self._only_read, uses)):
            return f"earlier code can store `{name.id}`, give it another name, yield it or pass it to a call. A list can therefore hold it already, and `append` refuses such a child."
        if any(self._receives(each, owner) for each in uses):
            return f"earlier code calls a method on `{name.id}` and passes it a value read from `{ast.unparse(owner)}`. The method can put `{name.id}` in the list, and `append` refuses a child already in the list."
        return None

    def _always_runs(self, binding: NameBinding, name: ast.Name) -> bool:
        """Return whether ``binding`` runs each time before ``name`` is read."""
        if self._can_be_skipped(binding.node):
            return False
        bound = self.tracer.statement(binding.node)
        block = self._block(bound)
        node: ast.AST | None = name
        while node is not None:
            if any(node is each for each in block):
                return True
            node = self.source.parents.get(node)
        return False

    def _can_be_skipped(self, bound: ast.AST) -> bool:
        """Return whether the statement of ``bound`` can run and leave out the ``:=`` that binds it."""
        node = bound
        parent = self.source.parents[node]
        while not isinstance(parent, ast.stmt):
            if (
                (isinstance(parent, ast.BoolOp) and node is not parent.values[0])
                or (isinstance(parent, ast.IfExp) and node is not parent.test)
                or (isinstance(parent, ast.Compare) and node in parent.comparators[1:])
                or isinstance(parent, ast.match_case)
            ):
                return True
            node, parent = parent, self.source.parents[parent]
        return isinstance(parent, ast.Assert) and node is parent.msg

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

    def _reads(self, name: ast.Name, since: int) -> Iterator[ast.Name]:
        """Yield each read of the child between ``since`` and ``name``."""
        home = self.tracer.home(name)
        assert home is not None
        for node in ast.walk(home):
            if (
                isinstance(node, ast.Name)
                and node.id == name.id
                and isinstance(node.ctx, ast.Load)
                and since < self.source.start(node) < self.source.start(name)
            ):
                yield node

    def _walruses(self, bindings: list[NameBinding]) -> Iterator[ast.NamedExpr]:
        """Yield each ``:=`` expression among ``bindings``, whose value is the child."""
        for binding in bindings:
            parent = self.source.parents[binding.node]
            if isinstance(parent, ast.NamedExpr):
                yield parent

    def _receives(self, child: ast.expr, owner: ast.expr) -> bool:
        """Return whether a method called on ``child`` gets an argument that contains ``owner``."""
        node: ast.AST = child
        parent = self.source.parents[node]
        while isinstance(parent, ast.Attribute) or (
            isinstance(parent, ast.Call) and node is parent.func
        ):
            if isinstance(parent, ast.Call) and _passes(parent, owner):
                return True
            node, parent = parent, self.source.parents[parent]
        return False

    def _named_twice(self, binding: NameBinding) -> bool:
        """Return whether the statement of ``binding`` gives the child a second target."""
        parent = self.source.parents[binding.node]
        return isinstance(parent, ast.Assign) and len(parent.targets) > 1

    def _only_read(self, use: ast.Name | ast.NamedExpr) -> bool:
        """Return whether the code around ``use`` cannot store, rename, yield or pass on the child."""
        held: ast.AST = use
        node = self.source.parents[use]
        while isinstance(node, _HOLDERS):
            if isinstance(node, ast.IfExp) and held is node.test:
                return True
            held, node = node, self.source.parents[node]
        if isinstance(node, ast.Attribute):
            return held is use
        if isinstance(node, ast.Call):
            return held in node.args and self._calls_reader(node)
        if isinstance(node, ast.comprehension):
            return held in node.ifs
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, ast.Not)
        if isinstance(node, ast.Return):
            # A nested function can return the child to code that runs before the call.
            name = use.target if isinstance(use, ast.NamedExpr) else use
            return self.tracer.home(name) is not None
        return isinstance(node, _READING)

    def _calls_reader(self, call: ast.Call) -> bool:
        """Return whether ``call`` runs a builtin that keeps no reference to its argument."""
        func = call.func
        return (
            isinstance(func, ast.Name)
            and func.id in _READERS
            and not self.tracer.hides(func.id, call)
        )


def _passes(call: ast.Call, owner: ast.expr) -> bool:
    """Return whether an argument of ``call`` contains the expression ``owner``."""
    wanted = ast.dump(owner)
    return any(
        ast.dump(node) == wanted
        for argument in (*call.args, *call.keywords)
        for node in ast.walk(argument)
    )
