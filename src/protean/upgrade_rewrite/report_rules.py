"""Report the old forms that need a value only the author has.

Each rule reads one kind of place: a ``defaults`` method, a call to an element class, an
attribute, a query key, or a field of an event-sourced aggregate. The pass edits nothing.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator
from keyword import iskeyword

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.event_sourced_fields import (
    replays_until_rewritten,
    unapplied_fields,
)
from protean.upgrade_rewrite.field_catalog import (
    FIELD_HOLDERS,
    OBJECTS,
    CatalogField,
    FieldCatalog,
    Flattened,
    Role,
    labels,
)
from protean.upgrade_rewrite.field_form import project_links
from protean.upgrade_rewrite.findings import OldForm, guide, old_form
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import FUNCTIONS, dotted
from protean.upgrade_rewrite.source import Edit

_DEFAULTS_HOLDERS = {"Aggregate", "Entity", "Projection", "ValueObject"}
_FLATTENED_GUIDE = guide("a-value-object-field-takes-only-a-value-object")
_DICT_GUIDE = guide("a-constructor-refuses-a-dict-where-an-object-is-expected")
_QUERY_GUIDE = guide("queries-and-indexes-take-domain-names")
# Query functions whose keyword names are keys, and those whose text arguments are.
_KEYWORD_QUERIES = {"Q", "exclude", "filter", "find_by"}
_NAME_QUERIES = {"only", "order_by"}

_Found = Iterator[OldForm]


class ReportPass:
    """Report the old forms that the command cannot rewrite."""

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return no edits and no import changes, with one finding for each old form."""
        catalog = project_catalog(module.project)
        rules: list[Callable[[ModuleContext, FieldCatalog], _Found]] = [
            _defaults_methods,
            _element_calls,
            _attributes,
            _query_keys,
            _event_sourced_fields,
        ]
        forms = [form for rule in rules for form in rule(module, catalog)]
        # A name that a line reads twice gives the same finding twice.
        unique = {_key(form): form for form in forms}
        return [], sorted(unique.values(), key=_line), ImportChanges()


def project_catalog(project: Project) -> FieldCatalog:
    """Return the field catalogue of ``project``, building it once."""
    if project.catalog is None:
        project.catalog = FieldCatalog(project_links(project))
    return project.catalog


def _line(form: OldForm) -> int:
    return int((form.finding.element or "").rpartition(":")[2])


def _key(form: OldForm) -> tuple[str | None, str, str, str | None]:
    found = form.finding
    return found.element, found.code, found.detail, found.remediation


def _left(
    module: ModuleContext,
    code: str,
    node: ast.expr | ast.stmt | ast.keyword,
    fix: str,
) -> OldForm:
    """Return a finding that counts as a form left unchanged."""
    return old_form(
        code,
        module.source.path,
        node.lineno,
        detail=module.source.segment(node),
        remediation=f"Left unchanged: {fix}",
        left=True,
    )


def _text(module: ModuleContext, node: ast.expr) -> str:
    """Return the source of ``node`` on one line."""
    segment = module.source.segment(node)
    return ast.unparse(node) if "\n" in segment else segment


def _operand(module: ModuleContext, node: ast.expr) -> str:
    """Return the source of ``node``, in parentheses unless it is a name, an attribute, a call or an item."""
    text = _text(module, node)
    whole = isinstance(node, (ast.Name, ast.Attribute, ast.Call, ast.Subscript))
    return text if whole else f"({text})"


# --- ``defaults`` methods ----------------------------------------------------------


def _defaults_methods(module: ModuleContext, catalog: FieldCatalog) -> _Found:
    for cls in ast.walk(module.source.tree):
        if not isinstance(cls, ast.ClassDef):
            continue
        for statement in cls.body:
            if (
                isinstance(statement, FUNCTIONS[:2])
                and statement.name == "defaults"
                and catalog.classes.kind(ClassRef(module, cls)) in _DEFAULTS_HOLDERS
            ):
                yield old_form(
                    codes.DEFAULTS_HOOK_REMOVED,
                    module.source.path,
                    statement.lineno,
                    detail=module.source.line(statement.lineno).strip(),
                    remediation=(
                        "Protean no longer calls this method. Write a named factory"
                        " method: a class method that computes the value and passes it"
                        f" to the constructor. {guide('defaults-removed')}"
                    ),
                    behaviour=True,
                    unwritten=True,
                    level="info",
                )


# --- calls to an element class -----------------------------------------------------


def _element_calls(module: ModuleContext, catalog: FieldCatalog) -> _Found:
    resolve = _Callees(module, catalog)
    for call in ast.walk(module.source.tree):
        if not isinstance(call, ast.Call) or not (call.args or call.keywords):
            continue
        ref = resolve.element(call)
        if ref is None:
            continue
        if call.args:
            fix = _keyword_call(module, catalog, ref, call)
            yield _left(module, codes.POSITIONAL_CONSTRUCTION, call, fix)
        for keyword in call.keywords:
            yield from _element_keyword(module, catalog, ref, keyword)


class _Callees:
    """Resolve the element class that a call names, once for each scope and name."""

    def __init__(self, module: ModuleContext, catalog: FieldCatalog) -> None:
        self.module = module
        self.catalog = catalog
        self._found: dict[tuple[str, ast.AST | None], ClassRef | None] = {}

    def element(self, call: ast.Call) -> ClassRef | None:
        """Return the element class with fields that ``call`` constructs."""
        parts = dotted(call.func)
        if not parts:
            return None
        key = ".".join(parts), self._scope(call)
        if key not in self._found:
            self._found[key] = self._resolve(call)
        return self._found[key]

    def _scope(self, node: ast.AST) -> ast.AST | None:
        """Return the innermost function or class that holds ``node``."""
        parents = self.module.source.parents
        current = parents.get(node)
        while current is not None and not isinstance(
            current, (*FUNCTIONS, ast.ClassDef)
        ):
            current = parents.get(current)
        return current

    def _resolve(self, call: ast.Call) -> ClassRef | None:
        ref = self.catalog.shapes.named(self.module, call.func, call)
        if ref is None or self.catalog.classes.kind(ref) not in FIELD_HOLDERS:
            return None
        return ref


# Arguments that name no field, so no ``**`` form can pass them.
_HOLD_NO_KEYS = (
    ast.Starred,
    ast.Constant,
    ast.JoinedStr,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.ListComp,
    ast.SetComp,
    ast.GeneratorExp,
)


def _keyword_call(
    module: ModuleContext, catalog: FieldCatalog, ref: ClassRef, call: ast.Call
) -> str:
    """Return the fix for a call that passes positional arguments."""
    name = _text(module, call.func)
    named = {k.arg: k.value for k in call.keywords if k.arg is not None}
    unpacked = [f"**{_text(module, k.value)}" for k in call.keywords if k.arg is None]
    entries = _entries(call.args[0]) if len(call.args) == 1 else None
    if entries is None:
        spread = _spread(module, call)
    else:
        spread, named = [], {**entries, **named}
    keywords = _keywords(module, catalog, ref, named)
    if spread is None or keywords is None:
        first = next(iter(catalog.fields(ref)), "field")
        advice = f"pass keyword arguments, such as `{name}({first}=...)`."
    else:
        arguments = ", ".join([*spread, *keywords, *unpacked])
        advice = f"pass keyword arguments: `{name}({arguments})`."
        if spread and (keywords or unpacked):
            advice += (
                " Remove each key of the dict that the call also passes by keyword."
            )
        elif keywords and unpacked:
            advice += " Remove each keyword that the unpacked dict also holds."
    return f"{advice} {guide('construction-takes-keyword-arguments-only')}"


def _spread(module: ModuleContext, call: ast.Call) -> list[str] | None:
    """Return the ``**`` argument that holds the positional dicts of ``call``, or ``None`` when unknown."""
    if any(isinstance(each, _HOLD_NO_KEYS) for each in call.args):
        return None
    if len(call.args) > 1:
        return [f"**({' | '.join(_text(module, each) for each in call.args)})"]
    held = call.args[0]
    if isinstance(held, ast.Dict):
        if any(
            isinstance(key, ast.Constant) and not isinstance(key.value, str)
            for key in held.keys
        ):
            return None
        return [f"**{_text(module, held)}"]
    return [f"**{_operand(module, held)}"]


def _entries(value: ast.expr) -> dict[str, ast.expr] | None:
    """Return the entries of a dict literal or a ``dict(...)`` call.

    ``None`` means that a key cannot be written as a keyword, or that ``value`` is neither.
    """
    if isinstance(value, ast.Call):
        if not _is_dict(value) or value.args or any(not k.arg for k in value.keywords):
            return None
        return {str(keyword.arg): keyword.value for keyword in value.keywords}
    if not isinstance(value, ast.Dict):
        return None
    found = {}
    for key, held in zip(value.keys, value.values, strict=True):
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            return None
        if not key.value.isidentifier() or iskeyword(key.value):
            return None
        found[key.value] = held
    return found


def _keywords(
    module: ModuleContext,
    catalog: FieldCatalog,
    ref: ClassRef,
    entries: dict[str, ast.expr],
) -> list[str] | None:
    """Return the keywords that pass ``entries`` to ``ref``, with an object for each dict or flattened name.

    ``None`` means that several fields can take a flattened name, or that ``entries``
    also passes the field that takes it.
    """
    fields, flattened = catalog.fields(ref), catalog.flattened_on(ref)
    texts: dict[str, str] = {}
    parts: dict[str, list[str]] = {}
    for name, value in entries.items():
        found = flattened.get(name, []) if name not in catalog.correct else []
        if not found:
            texts[name] = _value(module, catalog, fields.get(name), value)
            continue
        if len(found) > 1 or found[0].field in entries:
            return None
        attribute = _attribute(catalog, fields[found[0].field], found[0].attribute)
        text = _value(module, catalog, attribute, value)
        held = parts.setdefault(found[0].field, [])
        held.append(f"{found[0].attribute}={text}")
        texts[found[0].field] = f"{found[0].label}({', '.join(held)})"
    return [f"{name}={text}" for name, text in texts.items()]


def _element_keyword(
    module: ModuleContext, catalog: FieldCatalog, ref: ClassRef, keyword: ast.keyword
) -> _Found:
    """Yield the finding of a keyword that a constructor refuses."""
    name = keyword.arg
    if name is None:
        return
    flattened = catalog.flattened_on(ref).get(name, [])
    declared = catalog.fields(ref).get(name)
    if flattened and name not in catalog.correct:
        objects = _choices(f"{each.field}={each.label}(...)" for each in flattened)
        attributes = _choices(each.attribute for each in flattened)
        fix = (
            f"pass the value object: {objects}, with {attributes} among its arguments."
            f" {_FLATTENED_GUIDE}"
        )
        yield _left(module, codes.FLATTENED_VALUE_OBJECT_NAME, keyword, fix)
    elif (
        declared is not None and declared.role in OBJECTS and _held_dicts(keyword.value)
    ):
        built = _built(module, catalog, declared, keyword.value)
        fix = f"build the object: `{name}={built}`. {_DICT_GUIDE}"
        yield _left(module, codes.DICT_FOR_OBJECT, keyword, fix)


# --- dicts in place of objects -----------------------------------------------------


def _is_dict(value: ast.expr) -> bool:
    """Return whether ``value`` is a dict literal or a ``dict(...)`` call."""
    return isinstance(value, ast.Dict) or (
        isinstance(value, ast.Call) and dotted(value.func) == ["dict"]
    )


def _held_dicts(value: ast.expr) -> list[ast.expr]:
    """Return the dict that ``value`` writes, or each one that a list literal holds."""
    elements = value.elts if isinstance(value, ast.List) else [value]
    return [each for each in elements if _is_dict(each)]


def _value(
    module: ModuleContext,
    catalog: FieldCatalog,
    declared: CatalogField | None,
    value: ast.expr,
) -> str:
    """Return the text of ``value``, with an object for each dict that ``declared`` refuses."""
    if declared is None or declared.role not in OBJECTS or not _held_dicts(value):
        return _text(module, value)
    return _built(module, catalog, declared, value)


def _built(
    module: ModuleContext,
    catalog: FieldCatalog,
    declared: CatalogField,
    value: ast.expr,
) -> str:
    """Return what ``declared`` takes in place of ``value``, which holds a dict."""
    if declared.role is not Role.CHILDREN:
        return _object(module, catalog, declared, _held_dicts(value)[0])
    elements = value.elts if isinstance(value, ast.List) else [value]
    texts = [
        _object(module, catalog, declared, each)
        if _is_dict(each)
        else _text(module, each)
        for each in elements
    ]
    return f"[{', '.join(texts)}]"


def _object(
    module: ModuleContext, catalog: FieldCatalog, declared: CatalogField, held: ast.expr
) -> str:
    """Return the call that builds one object of ``declared`` from the dict ``held``."""
    entries, keywords = _entries(held), None
    if entries is not None and declared.target is not None:
        keywords = _keywords(module, catalog, declared.target, entries)
    elif entries is not None:
        keywords = [f"{name}={_text(module, each)}" for name, each in entries.items()]
    return f"{declared.label}({'...' if keywords is None else ', '.join(keywords)})"


def _attribute(
    catalog: FieldCatalog, declared: CatalogField, name: str
) -> CatalogField | None:
    """Return the field ``name`` of the value object that ``declared`` holds."""
    target = declared.target
    return catalog.fields(target).get(name) if target is not None else None


# --- attributes --------------------------------------------------------------------


def _attributes(module: ModuleContext, catalog: FieldCatalog) -> _Found:
    for node in ast.walk(module.source.tree):
        if isinstance(node, ast.Attribute):
            yield from _flattened_attribute(module, catalog, node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            yield from _assigned_dict(module, catalog, node)


def _flattened_attribute(
    module: ModuleContext, catalog: FieldCatalog, node: ast.Attribute
) -> _Found:
    found = catalog.flattened.get(node.attr, [])
    if not found or node.attr in catalog.correct:
        return
    parent = module.source.parents.get(node)
    called = isinstance(parent, ast.Call) and parent.func is node
    if called or _is_module(module, catalog, node.value):
        return
    holder = _operand(module, node.value)
    paths = _choices(f"{holder}.{each.field}.{each.attribute}" for each in found)
    if isinstance(node.ctx, ast.Store):
        objects = _choices(f"{holder}.{each.field}" for each in found)
        fix = (
            f"read the value as {paths}. A value object is immutable, so assign a new"
            f" one to {objects} to change it."
        )
    else:
        fix = f"use {paths}."
    fix = f"{fix} {_FLATTENED_GUIDE}"
    yield _left(module, codes.FLATTENED_VALUE_OBJECT_NAME, node, fix)


def _is_module(
    module: ModuleContext, catalog: FieldCatalog, expression: ast.expr
) -> bool:
    """Return whether ``expression`` names an imported module."""
    parts = dotted(expression)
    if not parts:
        return False
    if parts[0] in module.scope.modules and not module.scope.is_local(
        parts[0], expression
    ):
        return True
    bindings = catalog.classes.fields.bindings(module, expression, expression)
    return any(isinstance(binding.node, ast.Module) for binding in bindings)


def _assigned_dict(
    module: ModuleContext, catalog: FieldCatalog, statement: ast.Assign | ast.AnnAssign
) -> _Found:
    """Yield the finding of a dict that ``statement`` assigns to an object field."""
    value = statement.value
    if value is None or not _held_dicts(value):
        return
    targets = (
        statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    )
    for target in targets:
        if not isinstance(target, ast.Attribute) or target.attr in catalog.containers:
            continue
        fields = list(labels(catalog.objects.get(target.attr, [])))
        if fields:
            built = _choices(_built(module, catalog, each, value) for each in fields)
            fix = f"assign an object: {built}. {_DICT_GUIDE}"
            yield _left(module, codes.DICT_FOR_OBJECT, statement, fix)


# --- query keys --------------------------------------------------------------------


def _query_keys(module: ModuleContext, catalog: FieldCatalog) -> _Found:
    for call in ast.walk(module.source.tree):
        if isinstance(call, ast.Call):
            for node, key in _keys(call, _query_function(module, call)):
                yield from _query_key(module, catalog, node, key)


def _keys(
    call: ast.Call, function: str
) -> Iterator[tuple[ast.keyword | ast.Constant, str]]:
    """Yield each query key that ``call`` writes out, with the node that holds it."""
    if function in _KEYWORD_QUERIES:
        for keyword in call.keywords:
            if keyword.arg is not None:
                yield keyword, keyword.arg
    elif function in _NAME_QUERIES:
        for text in _texts(call):
            yield text, str(text.value)


def _query_function(module: ModuleContext, call: ast.Call) -> str:
    """Return the name of the function that ``call`` runs, following an alias of ``Q``."""
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if not isinstance(call.func, ast.Name):
        return ""
    path, level, name = module.scope.imported.get(call.func.id, (None, 0, ""))
    aliased = name == "Q" and not level and (path or "").split(".")[0] == "protean"
    return "Q" if aliased else call.func.id


def _texts(call: ast.Call) -> Iterator[ast.Constant]:
    """Yield each positional or ``order_by=`` text of ``call``, on its own or in a list or a tuple."""
    values = [
        *call.args,
        *(keyword.value for keyword in call.keywords if keyword.arg == "order_by"),
    ]
    for value in values:
        elements = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
        for element in elements:
            if isinstance(element, ast.Constant) and isinstance(element.value, str):
                yield element


def _query_key(
    module: ModuleContext,
    catalog: FieldCatalog,
    node: ast.keyword | ast.Constant,
    key: str,
) -> _Found:
    """Yield the finding of a key that is a flattened, stored or association name."""
    prefix = "-" if key.startswith("-") else ""
    name, separator, lookup = key.removeprefix("-").partition("__")
    suffix = f"{separator}{lookup}"
    if name not in catalog.correct and (
        paths := [
            *(_path(each) for each in catalog.flattened.get(name, [])),
            *catalog.stored.get(name, []),
        ]
    ):
        keys = _choices(f"{prefix}{path}{suffix}" for path in paths)
        fix = f"query by the domain name: {keys}. {_QUERY_GUIDE}"
        yield _left(module, codes.STORED_NAME_QUERY_KEY, node, fix)
    elif name in catalog.links_of and name not in catalog.queryable:
        keys = _choices(f"{prefix}{link}{suffix}" for link in catalog.links_of[name])
        fix = (
            f"query by the attribute that holds the link: {keys}. Its value is an"
            f" identifier. {_QUERY_GUIDE}"
        )
        yield _left(module, codes.ASSOCIATION_NAME_QUERY_KEY, node, fix)


def _path(flattened: Flattened) -> str:
    return f"{flattened.field}__{flattened.attribute}"


def _choices(texts: Iterator[str]) -> str:
    """Return each of ``texts`` as code, joined with ``or``."""
    return " or ".join(f"`{text}`" for text in dict.fromkeys(texts))


# --- event-sourced aggregates --------------------------------------------------------


def _event_sourced_fields(module: ModuleContext, catalog: FieldCatalog) -> _Found:
    project = module.project
    if project.unapplied is None:
        project.unapplied = unapplied_fields(catalog)
    for declared in project.unapplied.get(module.source.path.resolve(), []):
        reference = declared.role is Role.REFERENCE
        name = (catalog.link(declared) if reference else None) or declared.name
        cause = (
            "so, once the new form gives its default through a function, it holds"
            if replays_until_rewritten(declared)
            else "so it holds"
        )
        yield old_form(
            codes.EVENT_SOURCED_FIELD_NOT_APPLIED,
            module.source.path,
            declared.statement.lineno,
            detail=module.source.segment(declared.statement),
            remediation=(
                f"No `@apply` method sets `{name}`, {cause} `None` when Protean"
                " replays the events. Carry the field on the creation event, and assign"
                f" `self.{name}` in the `@apply` method of that event. See the section"
                ' "Carry the field on the creation event":'
                f" {guide('carry-the-field-on-the-creation-event').removeprefix('See ')}"
            ),
            behaviour=True,
            unwritten=True,
        )
