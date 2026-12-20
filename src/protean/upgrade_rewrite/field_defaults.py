"""Sort old field defaults into values and factories from source alone."""

from __future__ import annotations

import ast
import builtins

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_types import EnumInfo, EnumResolver

_MISSING = object()
_FACTORY_MODULES = {"datetime", "uuid"}


class DefaultSorter:
    """Classify a default without evaluating application expressions."""

    def __init__(self, module: ModuleContext) -> None:
        self.module = module
        self.literals: dict[str, ast.expr] = {}
        self.callables = {
            statement.name
            for statement in module.source.tree.body
            if isinstance(
                statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            )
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
                if isinstance(target, ast.Name):
                    self.literals[target.id] = value

    def sort(
        self, expression: ast.expr, enum: EnumInfo | None
    ) -> tuple[str, bool] | None:
        """Return ``(source, is_factory)``, or ``None`` when source is ambiguous."""
        if enum is not None:
            member = self._enum_member(expression, enum)
            return (member, False) if member is not None else None
        named_display = (
            self.literals.get(expression.id)
            if isinstance(expression, ast.Name)
            else None
        )
        if isinstance(named_display, (ast.List, ast.Dict, ast.Set)):
            return self._display(named_display)
        if isinstance(expression, (ast.List, ast.Dict, ast.Set)):
            return self._display(expression)
        if isinstance(expression, ast.Lambda):
            return self.module.source.segment(expression), True
        if (
            isinstance(expression, ast.Call)
            and isinstance(expression.func, ast.Name)
            and expression.func.id == "set"
            and not expression.args
            and not expression.keywords
        ):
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
        if self._factory_binding(expression):
            return self.module.source.segment(expression), True
        return None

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

    def _literal(self, expression: ast.expr) -> object:
        if isinstance(expression, ast.Name) and expression.id in self.literals:
            expression = self.literals[expression.id]
        try:
            return ast.literal_eval(expression)
        except (ValueError, TypeError):
            return _MISSING

    def _factory_binding(self, expression: ast.expr) -> bool:
        parts = _dotted(expression)
        if not parts:
            return False
        root = parts[0]
        imported = self.module.scope.imported.get(root)
        if imported is not None and not imported[1] and imported[0] in _FACTORY_MODULES:
            return True
        return self.module.scope.modules.get(root) in _FACTORY_MODULES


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
