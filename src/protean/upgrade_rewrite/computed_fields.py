"""Report each Pydantic ``@computed_field`` on a Protean element."""

from __future__ import annotations

import ast

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses
from protean.upgrade_rewrite.field_names import resolve_from
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.source import Edit

_PYDANTIC_MODULES = {"pydantic", "pydantic.fields"}

type _Method = ast.FunctionDef | ast.AsyncFunctionDef


class ComputedFieldPass:
    """Find ``@computed_field`` methods in the element classes and mixins of a module.

    The pass reports each one and leaves the source as it is.
    """

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return the findings of one module, with no edits and no import changes."""
        links = module.project.links
        classes = links.classes if links else ProjectClasses(module.project)
        declared = [
            node
            for node in ast.walk(module.source.tree)
            if isinstance(node, ast.ClassDef)
        ]
        declared.sort(key=lambda cls: cls.lineno)
        forms = [form for cls in declared for form in _forms(module, classes, cls)]
        return [], forms, ImportChanges()


def _forms(
    module: ModuleContext, classes: ProjectClasses, cls: ast.ClassDef
) -> list[OldForm]:
    methods = [
        method
        for method in cls.body
        if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(_is_computed_field(module, each) for each in method.decorator_list)
    ]
    kinds = _kinds(classes, ClassRef(module, cls)) if methods else set()
    if not kinds:
        return []
    return [
        old_form(
            codes.OLD_COMPUTED_FIELD,
            module.source.path,
            method.lineno,
            detail=f"`{cls.name}.{method.name}` is a Pydantic `@computed_field`.",
            remediation=_remediation(method, kinds),
            left=True,
        )
        for method in methods
    ]


def _is_computed_field(module: ModuleContext, decorator: ast.expr) -> bool:
    called = decorator.func if isinstance(decorator, ast.Call) else decorator
    return (
        resolve_from(module, called, {"computed_field"}, _PYDANTIC_MODULES) is not None
    )


def _kinds(classes: ProjectClasses, ref: ClassRef) -> set[str]:
    """Return the element kinds of ``ref`` and of each class that extends it."""
    found = (classes.kind(each) for each in [ref, *classes.descendants(ref)])
    return {kind for kind in found if kind is not None}


def _remediation(method: _Method, kinds: set[str]) -> str:
    if "Event" in kinds:
        return (
            f"Left unchanged: an event takes no computed field. Declare "
            f"`{method.name}` with `@property` alone."
        )
    if isinstance(method, ast.AsyncFunctionDef):
        return (
            f"Left unchanged: `@computed` takes no `async def`. Keep "
            f"`{method.name}` as an async method with no decorator, or write a "
            f"plain `def` with `@computed` from `protean.fields`."
        )
    annotate = (
        "" if method.returns is not None else " Annotate the type the method returns."
    )
    return (
        f"Left unchanged: replace `@computed_field` and `@property` on "
        f"`{method.name}` with `@computed` from `protean.fields`.{annotate}"
    )
