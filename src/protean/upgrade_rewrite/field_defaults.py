"""Sort old field defaults into values and factories from source alone."""

from __future__ import annotations

import ast
import builtins

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    EnumResolver,
    single_top_level_bindings,
)

_MISSING = object()
_FACTORY_MODULES = {"datetime", "uuid"}
_FACTORY_PATHS = {
    ("datetime", "date"),
    ("datetime", "date", "today"),
    ("datetime", "datetime"),
    ("datetime", "datetime", "now"),
    ("datetime", "datetime", "today"),
    ("datetime", "datetime", "utcnow"),
    ("datetime", "time"),
    ("datetime", "timedelta"),
    ("datetime", "timezone"),
    ("datetime", "tzinfo"),
    ("uuid", "uuid1"),
    ("uuid", "uuid4"),
}
_VALUE_PATHS = {
    ("datetime", "date", "max"),
    ("datetime", "date", "min"),
    ("datetime", "date", "resolution"),
    ("datetime", "datetime", "max"),
    ("datetime", "datetime", "min"),
    ("datetime", "datetime", "resolution"),
    ("datetime", "time", "max"),
    ("datetime", "time", "min"),
    ("datetime", "time", "resolution"),
    ("datetime", "timezone", "utc"),
    ("uuid", "NAMESPACE_DNS"),
    ("uuid", "NAMESPACE_OID"),
    ("uuid", "NAMESPACE_URL"),
    ("uuid", "NAMESPACE_X500"),
}


class DefaultSorter:
    """Classify a default without evaluating application expressions."""

    def __init__(self, module: ModuleContext) -> None:
        self.module = module
        self.literals: dict[str, ast.expr] = {}
        self.trusted = single_top_level_bindings(module.source)
        self.callables = {
            statement.name
            for statement in module.source.tree.body
            if isinstance(
                statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            )
            and statement.name in self.trusted
        }
        self.enums = EnumResolver(module)
        for statement in module.source.tree.body:
            if isinstance(statement, ast.Assign):
                value = statement.value
                targets = statement.targets
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                value = statement.value
                targets = [statement.target]
            else:
                continue
            try:
                ast.literal_eval(value)
            except (ValueError, TypeError):
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id in self.trusted:
                    self.literals[target.id] = value
        self.shared = _shared_mutable_names(module, self.literals)

    def sort(
        self, expression: ast.expr, enum: EnumInfo | None
    ) -> tuple[str, bool] | None:
        """Return ``(source, is_factory)``, or ``None`` when source is ambiguous."""
        if enum is not None:
            member = self._enum_member(expression, enum)
            return (member, False) if member is not None else None
        named_display = self._named_display(expression)
        if named_display is not None:
            assert isinstance(expression, ast.Name)
            if expression.id in self.shared:
                return None
            return self._display(named_display)
        if isinstance(expression, (ast.List, ast.Dict, ast.Set)):
            return self._display(expression)
        if isinstance(expression, ast.Lambda):
            return self.module.source.segment(expression), True
        if _empty_set_call(expression):
            return "set", True
        if (
            self._readable_enum_member(expression)
            or self._literal(expression) is not _MISSING
        ):
            return self.module.source.segment(expression), False
        if isinstance(expression, ast.Name) and (
            expression.id in self.callables or _builtin_type(expression.id)
        ):
            return expression.id, True
        factory = self._factory_binding(expression)
        if factory is not None:
            return self.module.source.segment(expression), factory
        return None

    def _named_display(self, expression: ast.expr) -> ast.expr | None:
        if not isinstance(expression, ast.Name):
            return None
        value = self.literals.get(expression.id)
        return value if isinstance(value, (ast.List, ast.Dict, ast.Set)) else None

    def _display(self, expression: ast.expr) -> tuple[str, bool]:
        """Return a fresh factory for a list, dict or set display."""
        factory = {ast.List: "list", ast.Dict: "dict", ast.Set: "set"}[type(expression)]
        if _empty(expression):
            return factory, True
        return f"lambda: {self.module.source.segment(expression)}", True

    def _readable_enum_member(self, expression: ast.expr) -> bool:
        """Return whether ``expression`` is a member of an Enum the project reads."""
        if not isinstance(expression, ast.Attribute):
            return False
        enum = self.enums.resolve(expression.value)
        return enum is not None and expression.attr in enum.members

    def _enum_member(self, expression: ast.expr, enum: EnumInfo) -> str | None:
        parts = _dotted(expression)
        enum_name = enum.annotation.rsplit(".", 1)[-1]
        if len(parts) >= 2 and parts[-2] == enum_name and parts[-1] in enum.members:
            return self.module.source.segment(expression)
        if (
            len(parts) >= 3
            and parts[-3] == enum_name
            and parts[-1] == "value"
            and parts[-2] in enum.members
        ):
            text = self.module.source.segment(expression)
            return text[: -len(".value")]
        value = self._literal(expression)
        if value is _MISSING:
            return None
        member = next(
            (
                name
                for name, member_value in enum.members.items()
                if member_value == value
            ),
            None,
        )
        return f"{enum.annotation}.{member}" if member is not None else None

    def transition_map(self, expression: ast.Dict, enum: EnumInfo) -> str:
        """Return the source of a ``transitions`` map with inline states as members.

        Inline states are the keys and the items of a list, tuple or set of
        targets. Any other target expression keeps its source, and so does a
        state that names no member.
        """
        source = self.module.source
        start = source.start(expression)
        text = source.segment(expression)
        for state in reversed(_states(expression)):
            member = self._enum_member(state, enum)
            if member is not None:
                left, right = source.start(state) - start, source.end(state) - start
                text = text[:left] + member + text[right:]
        return text

    def is_none(self, expression: ast.expr) -> bool:
        """Return whether an expression is a literal ``None`` or names one."""
        return self._literal(expression) is None

    def is_empty_text(self, expression: ast.expr) -> bool:
        """Return whether an expression is a literal ``""`` or names one."""
        return self._literal(expression) == ""

    def _literal(self, expression: ast.expr) -> object:
        if isinstance(expression, ast.Name) and expression.id in self.literals:
            expression = self.literals[expression.id]
        try:
            return ast.literal_eval(expression)
        except (ValueError, TypeError):
            return _MISSING

    def _factory_binding(self, expression: ast.expr) -> bool | None:
        """Return whether an imported path is a known factory or value."""
        parts = _dotted(expression)
        if not parts:
            return None
        root = parts[0]
        if root not in self.trusted:
            return None
        imported = self.module.scope.imported.get(root)
        if imported is not None and not imported[1] and imported[0] in _FACTORY_MODULES:
            path = (imported[0], imported[2], *parts[1:])
        elif self.module.scope.modules.get(root) in _FACTORY_MODULES:
            path = (self.module.scope.modules[root], *parts[1:])
        else:
            return None
        if path in _FACTORY_PATHS:
            return True
        if path in _VALUE_PATHS:
            return False
        return None


def _shared_mutable_names(
    module: ModuleContext, literals: dict[str, ast.expr]
) -> set[str]:
    """Return mutable literal names read anywhere other than as a ``default=``.

    Any other read can alias, pass on or mutate the object, so its contents
    at the field declaration are unknown from source alone.
    """
    names = {
        name
        for name, value in literals.items()
        if isinstance(value, (ast.List, ast.Dict, ast.Set))
    }
    shared: set[str] = set()
    for node in ast.walk(module.source.tree):
        if not (
            isinstance(node, ast.Name)
            and node.id in names
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = module.source.parents.get(node)
        if not (isinstance(parent, ast.keyword) and parent.arg == "default"):
            shared.add(node.id)
    return shared


def _states(expression: ast.Dict) -> list[ast.expr]:
    """Return the keys and inline target items of a ``transitions`` dict, in source order."""
    states: list[ast.expr] = []
    for key, targets in zip(expression.keys, expression.values, strict=True):
        if key is not None:
            states.append(key)
        if isinstance(targets, (ast.List, ast.Tuple, ast.Set)):
            states.extend(targets.elts)
    return states


def _empty_set_call(expression: ast.expr) -> bool:
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Name)
        and expression.func.id == "set"
        and not expression.args
        and not expression.keywords
    )


def _empty(expression: ast.expr) -> bool:
    if isinstance(expression, ast.Dict):
        return not expression.keys
    assert isinstance(expression, (ast.List, ast.Set))
    return not expression.elts


def _builtin_type(name: str) -> bool:
    value = getattr(builtins, name, None)
    return isinstance(value, type)


def _dotted(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return []
