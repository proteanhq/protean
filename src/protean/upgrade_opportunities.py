"""Opportunity detectors for ``protean upgrade --check --opportunities``."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from protean.domain.config import Config2
from protean.fields.spec import _coerce_sanitize_flag
from protean.ir.analysis.source_provider import SourceProvider
from protean.upgrade import UpgradeFinding, _summarise
from protean.upgrade_uow import _root_name

if TYPE_CHECKING:
    from protean.domain import Domain

# A parsed module, as yielded by SourceProvider.iter_trees().
Tree = tuple[str, ast.Module]
Version = tuple[int, int, int]


class Configured(Protocol):
    """An object with a domain's configuration."""

    @property
    def config(self) -> Mapping[str, Any]:
        """The configuration, by section name."""
        ...


# A detector also takes the domain, or its config file. A behavior-change detector
# reads the config before it reports a site, because the config may already handle
# the change.
Detector = Callable[[list[Tree], Version, Configured], list[UpgradeFinding]]

# Each constant below holds the release a capability shipped in, as CHANGELOG.md
# records it. The version gate reads these constants and never a live import. So
# a detector gives the same verdict on every run.

# The query API that replaces raw SQL: Q(field__isnull=), F() column comparisons,
# and QuerySet.count(), .only() and .all(with_total=False). Query handlers and
# domain.dispatch() shipped earlier, in 0.15.0.
_QUERY_API_RELEASE = "0.16.0"
# DomainContextMiddleware, which sets up the domain context and correlation IDs
# for FastAPI.
_MIDDLEWARE_RELEASE = "0.15.0"
# The outbox processor, with retry, backoff and a dead-letter queue.
_OUTBOX_RELEASE = "0.14.0"
# The release that set the ``sanitize`` default of String and Text to False.
# Unlike the constants above, it marks a behavior change. The detector reports
# the sites that relied on the old default, once the pinned version reaches this
# release.
_SANITIZE_DEFAULT_RELEASE = "0.18.0"


def parse_version(version: str) -> Version:
    """Parse a ``MAJOR.MINOR.PATCH`` string to a tuple of ints for comparison.

    The parser reads only the leading digits of each of the first three
    dot-separated parts. A version with a PEP 440 suffix (``0.16.0rc1``,
    ``0.17.0.dev1``) then compares by its numeric core. A missing part reads as
    ``0``.
    """
    numbers: list[int] = []
    for part in version.strip().split(".")[:3]:
        digits = ""
        for char in part:
            if char.isdigit():
                digits += char
            else:
                break
        numbers.append(int(digits) if digits else 0)
    while len(numbers) < 3:
        numbers.append(0)
    return (numbers[0], numbers[1], numbers[2])


def _owned(release: str, pinned: Version) -> bool:
    return parse_version(release) <= pinned


def _sqlalchemy_text_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Return the names in *tree* that reach ``sqlalchemy.text``.

    Only these imports count, so the detector does not flag an unrelated
    ``text(...)`` call.

    Returns:
        The bare names bound to ``sqlalchemy.text``, and the names bound to the
        ``sqlalchemy`` module. A module name reaches ``text`` as an attribute
        call, such as ``sa.text(...)``.
    """
    direct: set[str] = set()
    module_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            module_aliases.update(_sqlalchemy_module_aliases(node))
        elif isinstance(node, ast.ImportFrom):
            direct.update(_sqlalchemy_text_imports(node))
    return direct, module_aliases


def _sqlalchemy_module_aliases(node: ast.Import) -> list[str]:
    return [
        alias.asname or alias.name.split(".")[0]
        for alias in node.names
        if alias.name == "sqlalchemy" or alias.name.startswith("sqlalchemy.")
    ]


def _sqlalchemy_text_imports(node: ast.ImportFrom) -> list[str]:
    if not node.module or node.module.split(".")[0] != "sqlalchemy":
        return []
    return [alias.asname or "text" for alias in node.names if alias.name == "text"]


def _leftmost_name(node: ast.expr) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _is_text_call(node: ast.Call, direct: set[str], module_aliases: set[str]) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in direct
    if isinstance(func, ast.Attribute) and func.attr == "text":
        # Match on the root of the chain, so both `sqlalchemy.text(...)` and
        # `sqlalchemy.sql.text(...)` resolve to the bound `sqlalchemy` alias.
        return _leftmost_name(func.value) in module_aliases
    return False


def _raw_sql_sites(trees: list[Tree]) -> list[str]:
    sites: list[str] = []
    for module_name, tree in trees:
        direct, module_aliases = _sqlalchemy_text_names(tree)
        if not direct and not module_aliases:
            continue
        sites.extend(
            f"{module_name}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _is_text_call(node, direct, module_aliases)
        )
    return sites


def _detect_raw_sql(
    trees: list[Tree], pinned: Version, domain: Configured
) -> list[UpgradeFinding]:
    if not _owned(_QUERY_API_RELEASE, pinned):
        return []
    sites = _raw_sql_sites(trees)
    if not sites:
        return []
    return [
        UpgradeFinding(
            code="OPPORTUNITY_QUERY_API",
            level="info",
            title=f"{len(sites)} raw `sqlalchemy.text()` SQL site(s)",
            detail=(
                f"The query API shipped in {_QUERY_API_RELEASE} covers most of "
                "what raw SQL is reached for: `Q(field__isnull=)`, `F()` column "
                "comparisons, `QuerySet.count()`, `.only()`, and "
                "`.all(with_total=False)`, dispatched through a `QueryHandler` "
                "and `domain.dispatch()`. Found at: "
                f"{_summarise(sorted(sites))}."
            ),
            remediation=(
                "Review each site: where it is a filter, count, or projection, "
                "the query API expresses it without hand-written SQL and stays "
                "portable across adapters."
            ),
        )
    ]


# Middlewares that Protean, Starlette, FastAPI or uvicorn ships. A user who
# registers one of them hand-rolls nothing. `DomainContextMiddleware` is
# Protean's own. The others handle CORS, gzip, host allow-listing, sessions and
# similar jobs. `DomainContextMiddleware` replaces none of them. Without this list
# the detector would flag a correct `app.add_middleware(CORSMiddleware)`.
_FRAMEWORK_MIDDLEWARES = frozenset(
    {
        "DomainContextMiddleware",
        "CORSMiddleware",
        "GZipMiddleware",
        "TrustedHostMiddleware",
        "SessionMiddleware",
        "HTTPSRedirectMiddleware",
        "WSGIMiddleware",
        "AuthenticationMiddleware",
        "ServerErrorMiddleware",
        "ExceptionMiddleware",
        "ProxyHeadersMiddleware",
    }
)

# The top-level packages that ship a standard middleware.
_MIDDLEWARE_MODULE_ROOTS = frozenset({"starlette", "fastapi", "uvicorn", "protean"})

# Only Protean's field factories count. A ``String`` imported from another
# package, such as SQLAlchemy, is not a field declaration.
_FIELD_MODULE_ROOT = "protean"
_FIELD_MODULE = "protean.fields"


def _symbol_name(node: ast.expr) -> str | None:
    """Return the final symbol an attribute chain names, or ``None`` otherwise.

    The function returns ``"CORSMiddleware"`` for both ``CORSMiddleware`` and
    ``starlette.middleware.cors.CORSMiddleware``. So a class matches by name
    whether the source imports it directly or reaches it through its module.
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_custom_middleware_class(node: ast.ClassDef) -> bool:
    """Return whether *node* is a user-defined ASGI middleware."""
    for base in node.bases:
        if _symbol_name(base) == "BaseHTTPMiddleware":
            return True
    for item in node.body:
        if (
            isinstance(item, ast.AsyncFunctionDef)
            and item.name == "dispatch"
            and any(arg.arg == "call_next" for arg in item.args.args)
        ):
            return True
    return False


def _import_aliases(tree: ast.Module) -> dict[str, str]:
    """Map each framework ``import ... as`` alias to the symbol it renames.

    ``from starlette.middleware.cors import CORSMiddleware as CORS`` maps ``CORS``
    to ``CORSMiddleware``. So the detector recognises ``add_middleware(CORS)`` as
    a standard middleware and reports nothing. Only imports from
    ``_MIDDLEWARE_MODULE_ROOTS`` count. So the detector still flags a user's own
    class with a standard name (``from myapp.mw import CORSMiddleware as CORS``).
    """
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        if node.module.split(".")[0] not in _MIDDLEWARE_MODULE_ROOTS:
            continue
        for alias in node.names:
            if alias.asname:
                aliases[alias.asname] = alias.name.split(".")[-1]
    return aliases


def _custom_middleware_sites(trees: list[Tree]) -> list[str]:
    sites: list[str] = []
    for module_name, tree in trees:
        aliases = _import_aliases(tree)
        sites.extend(
            f"{module_name}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef | ast.Call)
            and _is_custom_middleware_site(node, aliases)
        )
    return sites


def _is_custom_middleware_site(
    node: ast.ClassDef | ast.Call, aliases: dict[str, str]
) -> bool:
    """Return whether *node* defines or registers a non-framework middleware."""
    if isinstance(node, ast.ClassDef):
        return _is_custom_middleware_class(node)
    if (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_middleware"
        and node.args
    ):
        added = _symbol_name(node.args[0])
        if added is None:
            return False
        resolved = aliases.get(added, added)
        return resolved not in _FRAMEWORK_MIDDLEWARES
    return False


def _detect_custom_middleware(
    trees: list[Tree], pinned: Version, domain: Configured
) -> list[UpgradeFinding]:
    if not _owned(_MIDDLEWARE_RELEASE, pinned):
        return []
    sites = _custom_middleware_sites(trees)
    if not sites:
        return []
    return [
        UpgradeFinding(
            code="OPPORTUNITY_DOMAIN_CONTEXT_MIDDLEWARE",
            level="info",
            title=f"{len(sites)} custom ASGI middleware site(s)",
            detail=(
                f"`DomainContextMiddleware` shipped in {_MIDDLEWARE_RELEASE} and "
                "wires the domain context plus correlation-id propagation "
                "(X-Correlation-ID in and out) for FastAPI apps. Found at: "
                f"{_summarise(sorted(sites))}."
            ),
            remediation=(
                "Where the custom middleware exists to set up domain context or "
                "correlation wiring, `DomainContextMiddleware` covers it. Register "
                "it with `app.add_middleware(DomainContextMiddleware, domain=...)`."
            ),
        )
    ]


# A status field with two or more of these choices is a hand-rolled work queue.
# The set holds only queue states, so a plain `status` field with domain choices
# such as {active, inactive} does not match.
_QUEUE_CHOICE_VOCAB = frozenset(
    {
        "pending",
        "queued",
        "processing",
        "in_progress",
        "inprogress",
        "done",
        "completed",
        "complete",
        "succeeded",
        "success",
        "failed",
        "failure",
        "error",
        "errored",
        "retry",
        "retrying",
        "dead",
        "dlq",
        "abandoned",
        "sent",
        "published",
    }
)


def _string_choices(call: ast.Call) -> set[str]:
    """Return the lowercased string choices passed literally to a field.

    An enum reference (``choices=Status``) has no readable members, so it gives an
    empty set.
    """
    for keyword in call.keywords:
        if keyword.arg != "choices":
            continue
        if not isinstance(keyword.value, ast.List | ast.Tuple):
            continue
        values: set[str] = set()
        for element in keyword.value.elts:
            if isinstance(element, ast.Constant) and isinstance(element.value, str):
                values.add(element.value.strip().lower())
        return values
    return set()


def _is_status_target(targets: list[str]) -> bool:
    return any(name in ("status", "state") or "status" in name for name in targets)


def _assignment_targets(node: ast.Assign | ast.AnnAssign) -> list[str]:
    raw = node.targets if isinstance(node, ast.Assign) else [node.target]
    return [name for name in (_root_name(t) for t in raw) if name is not None]


def _queue_status_sites(trees: list[Tree]) -> list[str]:
    sites: list[str] = []
    for module_name, tree in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign | ast.AnnAssign):
                continue
            value = node.value
            if not isinstance(value, ast.Call):
                continue
            if not _is_status_target(_assignment_targets(node)):
                continue
            choices = _string_choices(value)
            if len(choices & _QUEUE_CHOICE_VOCAB) >= 2:
                sites.append(f"{module_name}:{node.lineno}")
    return sites


def _detect_queue_status(
    trees: list[Tree], pinned: Version, domain: Configured
) -> list[UpgradeFinding]:
    if not _owned(_OUTBOX_RELEASE, pinned):
        return []
    sites = _queue_status_sites(trees)
    if not sites:
        return []
    return [
        UpgradeFinding(
            code="OPPORTUNITY_OUTBOX",
            level="info",
            title=f"{len(sites)} queue-like status field(s)",
            detail=(
                f"The outbox shipped in {_OUTBOX_RELEASE} and handles reliable "
                "delivery with retry, backoff, and a dead-letter queue. A "
                "status field cycling through queue states (pending / processing "
                "/ done / failed) is usually a hand-rolled queue the outbox now "
                f"covers. Found at: {_summarise(sorted(sites))}."
            ),
            remediation=(
                "Where the status field tracks work to be swept, raise a domain "
                "event and let the outbox deliver it, rather than polling the "
                "table yourself."
            ),
        )
    ]


# The field factories whose ``sanitize`` default changed.
_FIELD_FACTORIES = frozenset({"String", "Text"})

# Arguments to these container factories are content specs.
# ``List(String(max_length=50))`` types the list's items. The container reads only
# the inner spec's type and choices, and never attaches its sanitization
# validator. So the inner ``String`` was not sanitized before the default changed
# either. It is not a migration site.
_CONTENT_SPEC_FACTORIES = frozenset({"List", "Dict"})

# Every symbol whose Protean binding the scan resolves.
_TRACKED_SYMBOLS = _FIELD_FACTORIES | _CONTENT_SPEC_FACTORIES

# The position of ``sanitize`` in each factory's signature. ``Text(True)`` and
# ``String(255, None, True)`` are explicit opt-ins that a keyword-only scan would
# miss.
_SANITIZE_POSITION = {"String": 2, "Text": 0}


def _domain_sanitize_default(domain: Configured) -> bool:
    """Return the domain's ``[field_defaults] sanitize`` default.

    The value goes through the field layer's coercion. So an interpolated string
    such as ``"${SANITIZE|true}"`` reads the same here as in the field layer. A
    missing key gives the framework default, ``False``.

    Only a missing key falls back. A malformed section raises, and
    ``run_opportunity_checks`` reports the error as a ``CHECK_FAILED`` finding.
    The detector cannot tell which sites need a migration without the default.
    """
    try:
        raw = domain.config["field_defaults"]["sanitize"]
    except KeyError:
        return False
    return _coerce_sanitize_flag(raw)


def _module_is_fields(path: str) -> bool:
    return path == _FIELD_MODULE or path.startswith(_FIELD_MODULE + ".")


def _dotted_prefix(node: ast.Attribute) -> tuple[str, list[str]] | None:
    """Return the root name and middle attributes of an attribute chain.

    ``a.b.c.Sym`` gives ``("a", ["b", "c"])``.
    """
    parts: list[str] = []
    current: ast.expr = node.value
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if not isinstance(current, ast.Name):
        return None
    parts.reverse()
    return current.id, parts


def _apply_import(
    node: ast.Import | ast.ImportFrom,
    factories: dict[str, str],
    modules: dict[str, str],
) -> None:
    """Apply one import statement to a scope's binding maps.

    A match on the trailing symbol alone fails both ways.
    ``from protean.fields import String as StringField`` declares a field, and the
    trailing name misses it. ``from sqlalchemy import String`` declares no field,
    and the trailing name matches it. Both cases matter, because this detector is
    the migration check for a silent behavior change.

    A binding replaces what the name held before, so a later import shadows an
    earlier one, as in Python. The maps record full module paths, so
    ``import protean`` reaches ``protean.fields.String`` but not
    ``protean.other.String``.
    """
    if isinstance(node, ast.ImportFrom):
        _apply_import_from(node, factories, modules)
    else:
        _apply_plain_import(node, factories, modules)


def _apply_import_from(
    node: ast.ImportFrom, factories: dict[str, str], modules: dict[str, str]
) -> None:
    module = node.module or ""
    for alias in node.names:
        if alias.name == "*":
            _apply_star_import(module, factories, modules)
            continue
        local = alias.asname or alias.name
        factories.pop(local, None)
        modules.pop(local, None)
        if _module_is_fields(module) and alias.name in _TRACKED_SYMBOLS:
            factories[local] = alias.name
            continue
        # ``from protean import fields`` names a submodule, which the call site
        # reaches by attribute access.
        path = f"{module}.{alias.name}" if module else alias.name
        if _module_is_fields(path):
            modules[local] = path


def _apply_star_import(
    module: str, factories: dict[str, str], modules: dict[str, str]
) -> None:
    # ``from protean.fields import *`` binds every name the module exports, so the
    # scan assumes the tracked names under their own spelling. Leaving them
    # unbound would drop the whole module from the migration checklist without a
    # warning.
    if _module_is_fields(module):
        factories.update({name: name for name in _TRACKED_SYMBOLS})
        return
    # A star import from another module may or may not export these names, and
    # the scan cannot tell. A kept binding may have been overwritten. So the scan
    # drops the tracked bindings, the same way it skips a site with an unreadable
    # argument.
    for name in _TRACKED_SYMBOLS:
        factories.pop(name, None)
        modules.pop(name, None)


def _apply_plain_import(
    node: ast.Import, factories: dict[str, str], modules: dict[str, str]
) -> None:
    for alias in node.names:
        # ``import a.b.c`` binds ``a``; ``import a.b.c as x`` binds ``x`` to the
        # full path.
        local = alias.asname or alias.name.split(".")[0]
        path = alias.name if alias.asname else alias.name.split(".")[0]
        factories.pop(local, None)
        modules.pop(local, None)
        # The root package still reaches the fields module by attribute access,
        # so keep it and check the full path at the call site.
        if path == _FIELD_MODULE_ROOT or _module_is_fields(path):
            modules[local] = path


class _Scope(NamedTuple):
    """A nested lexical scope and the names it binds on entry."""

    body: list[ast.stmt]
    bound: frozenset[str]


def _split_scopes(stmt: ast.stmt) -> tuple[list[ast.AST], list[_Scope], set[str]]:
    """Split one statement into its own nodes, its nested scopes and the names it binds.

    A nested scope gets its own binding maps, so an import inside a helper cannot
    shadow a name the module bound at the top. Functions, classes, lambdas and
    comprehensions each open a scope. Python runs decorators, base classes,
    argument defaults and the iterables a comprehension walks in the enclosing
    scope. So they stay with the statement's own nodes.
    """
    own: list[ast.AST] = []
    nested: list[_Scope] = []
    bound: set[str] = set()
    stack: list[ast.AST] = [stmt]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # The name itself is bound in the enclosing scope.
            bound.add(node.name)
            nested.append(_definition_scope(node, stack))
            continue
        if isinstance(node, ast.Lambda):
            nested.append(_lambda_scope(node, stack))
            continue
        if isinstance(
            node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
        ):
            nested.append(_comprehension_scope(node, stack))
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        own.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return own, nested, bound


def _definition_scope(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, stack: list[ast.AST]
) -> _Scope:
    """Return the scope a function or class body opens.

    The decorators, base classes and default arguments run in the enclosing scope,
    so the function pushes them onto *stack*.
    """
    stack.extend(node.decorator_list)
    if isinstance(node, ast.ClassDef):
        stack.extend(node.bases)
        stack.extend(keyword.value for keyword in node.keywords)
        return _Scope(node.body, frozenset())
    stack.extend(ast.iter_child_nodes(node.args))
    return _Scope(node.body, _parameter_names(node.args))


def _lambda_scope(node: ast.Lambda, stack: list[ast.AST]) -> _Scope:
    """Return the scope a lambda body opens.

    The function pushes the lambda's argument nodes onto *stack*.
    """
    # ``lambda String: String()`` shadows the name for its body, and the
    # scan cannot know what the caller passes.
    stack.extend(ast.iter_child_nodes(node.args))
    return _Scope([_as_statement(node.body)], _parameter_names(node.args))


def _comprehension_scope(
    node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp,
    stack: list[ast.AST],
) -> _Scope:
    """Return the scope a comprehension opens.

    The function pushes the comprehension's iterables onto *stack*.
    """
    targets: set[str] = set()
    body: list[ast.stmt] = []
    for generator in node.generators:
        targets.update(_stored_names(generator.target))
        # The iterables are evaluated outside the comprehension's own
        # scope, so they keep the enclosing bindings.
        stack.append(generator.iter)
        body.extend(_as_statement(test) for test in generator.ifs)
    if isinstance(node, ast.DictComp):
        body.append(_as_statement(node.key))
        # From Python 3.15, ``{**d for d in ...}`` leaves ``value`` as None.
        if node.value is not None:
            body.append(_as_statement(node.value))
    else:
        body.append(_as_statement(node.elt))
    return _Scope(body, frozenset(targets))


def _as_statement(expr: ast.expr) -> ast.stmt:
    """Wrap an expression so a scope body is uniformly a list of statements."""
    return ast.copy_location(ast.Expr(value=expr), expr)


def _stored_names(target: ast.expr) -> set[str]:
    return {
        node.id
        for node in ast.walk(target)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }


def _parameter_names(args: ast.arguments) -> frozenset[str]:
    names = {arg.arg for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]}
    for extra in (args.vararg, args.kwarg):
        if extra is not None:
            names.add(extra.arg)
    return frozenset(names)


def _resolved_symbol(
    func: ast.expr, factories: dict[str, str], modules: dict[str, str]
) -> str | None:
    """Return the Protean symbol a call names, or ``None`` for any other symbol."""
    if isinstance(func, ast.Name):
        return factories.get(func.id)
    if isinstance(func, ast.Attribute) and func.attr in _TRACKED_SYMBOLS:
        prefix = _dotted_prefix(func)
        if prefix is None:
            return None
        root, parts = prefix
        base = modules.get(root)
        if base is None:
            return None
        path = ".".join([base, *parts])
        if _module_is_fields(path):
            return func.attr
    return None


def _content_spec_calls(
    nodes: list[ast.AST], factories: dict[str, str], modules: dict[str, str]
) -> set[int]:
    """Return the ``id()`` of each call passed as a content spec to a container.

    The container resolves the same way the field factories do. So
    ``from protean.fields import List as StringList`` still counts as a container.
    The scan skips its inner spec.
    """
    nested: set[int] = set()
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        if (
            _resolved_symbol(node.func, factories, modules)
            not in _CONTENT_SPEC_FACTORIES
        ):
            continue
        # ``List(List(String(max_length=50)))`` is a supported shape, and its
        # innermost spec is no more sanitized than the outer one. So the scan
        # marks every call in the chain, and not only the immediate argument.
        pending = [*node.args, *(kw.value for kw in node.keywords)]
        while pending:
            arg = pending.pop()
            if not isinstance(arg, ast.Call):
                continue
            nested.add(id(arg))
            if (
                _resolved_symbol(arg.func, factories, modules)
                in _CONTENT_SPEC_FACTORIES
            ):
                pending.extend([*arg.args, *(kw.value for kw in arg.keywords)])
    return nested


def _is_explicit_value(node: ast.expr) -> bool:
    """Return whether an argument expression declares something other than ``None``.

    ``FieldSpec`` reads ``sanitize=None`` and ``choices=None`` as unset, the same
    as a missing argument, so neither counts as a declaration. The scan counts any
    expression it cannot read (a name, a call, an attribute) as a declaration. So
    an unreadable expression skips the site, and the report leaves out a field
    that may have declared itself.
    """
    return not (isinstance(node, ast.Constant) and node.value is None)


def _declares_sanitize(node: ast.Call, factory: str) -> bool:
    """Return whether *node* declares ``sanitize``, by keyword or by position."""
    for keyword in node.keywords:
        if keyword.arg == "sanitize":
            return _is_explicit_value(keyword.value)
    position = _SANITIZE_POSITION[factory]
    if len(node.args) > position:
        return _is_explicit_value(node.args[position])
    return False


def _declares_choices(node: ast.Call) -> bool:
    """Return whether *node* declares a ``choices`` value other than ``None``."""
    return any(
        keyword.arg == "choices" and _is_explicit_value(keyword.value)
        for keyword in node.keywords
    )


def _relies_on_the_old_default(node: ast.Call, factory: str, nested: set[int]) -> bool:
    """Return whether a resolved field call leaves ``sanitize`` unset."""
    if id(node) in nested:
        return False
    if _declares_sanitize(node, factory) or _declares_choices(node):
        return False
    # In the AST, a ``**kwargs`` splat (``String(**opts)``) is a keyword with
    # ``arg is None``, and a ``*args`` splat is an ``ast.Starred``. A static scan
    # cannot read either, and either can hold ``sanitize`` or ``choices``. So the
    # scan skips the call, to avoid a false positive.
    if any(keyword.arg is None for keyword in node.keywords):
        return False
    return not any(isinstance(arg, ast.Starred) for arg in node.args)


def _scan_scope(
    module_name: str,
    body: list[ast.stmt],
    factories: dict[str, str],
    modules: dict[str, str],
    sites: list[str],
) -> None:
    """Append ``module:line`` to *sites* for each reliant call in *body*.

    The scan covers nested functions and classes too. A name resolves to what it
    held at that point in the source. So an import counts from where it appears.
    A nested scope sees the enclosing bindings, and a binding made inside it stays
    inside. The function does not change *factories* or *modules*.
    """
    factories = dict(factories)
    modules = dict(modules)

    for stmt in body:
        own, nested_scopes, bound = _split_scopes(stmt)

        _scan_own_nodes(module_name, own, factories, modules, sites)

        # For two shapes, the scan follows source order and Python does not. A
        # name bound anywhere in a function is local to the whole
        # function, so a call above a function-local import raises
        # ``UnboundLocalError``. A class body's bindings are not visible to scopes
        # nested in it. Matching Python would need a full symbol table, and both
        # shapes occur only in broken or unusual code.
        for scope in nested_scopes:
            # A parameter named after a tracked symbol shadows it inside the
            # function, and the scan cannot know what the caller passes.
            _scan_scope(
                module_name,
                scope.body,
                {k: v for k, v in factories.items() if k not in scope.bound},
                {k: v for k, v in modules.items() if k not in scope.bound},
                sites,
            )

        # When anything other than an import rebinds a name (``String =
        # make_factory()``, a ``for`` target, a ``with ... as``), the name no
        # longer holds the imported factory. The scan drops it after this
        # statement's own calls, because Python evaluates the right-hand side
        # first.
        for name in bound:
            factories.pop(name, None)
            modules.pop(name, None)


def _scan_own_nodes(
    module_name: str,
    own: list[ast.AST],
    factories: dict[str, str],
    modules: dict[str, str],
    sites: list[str],
) -> None:
    """Append ``module:line`` to *sites* for each reliant call in *own*.

    Each import in *own* changes *factories* and *modules* in place.
    """
    # The scan takes imports and calls in source order, so an import takes effect
    # from where it appears. A guarded import (``try: from protean.fields import
    # String``) binds the name for the code after it. A call above a later import
    # resolves against the binding it had at that point.
    interesting = [
        node for node in own if isinstance(node, (ast.Import, ast.ImportFrom, ast.Call))
    ]
    interesting.sort(key=lambda node: (node.lineno, node.col_offset))
    spec_calls = _content_spec_calls(own, factories, modules)
    for node in interesting:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _apply_import(node, factories, modules)
            continue
        factory = _resolved_symbol(node.func, factories, modules)
        if factory not in _FIELD_FACTORIES:
            continue
        if _relies_on_the_old_default(node, factory, spec_calls):
            sites.append(f"{module_name}:{node.lineno}")


def _sanitize_reliant_sites(trees: list[Tree]) -> list[str]:
    """Return the ``module:line`` of each field that relied on the old sanitize default.

    The scan skips a ``choices=`` field, because the framework never sanitized
    one: its value must match a declared choice exactly. It also skips a field
    that declares ``sanitize`` by keyword or by position. The new default does
    not apply to that field. A live domain on the new default cannot tell an
    unset field from an explicit ``sanitize=False``. So the scan reads the source.
    """
    sites: list[str] = []
    for module_name, tree in trees:
        _scan_scope(module_name, tree.body, {}, {}, sites)
    return sites


def _detect_default_sanitize(
    trees: list[Tree], pinned: Version, domain: Configured
) -> list[UpgradeFinding]:
    if not _owned(_SANITIZE_DEFAULT_RELEASE, pinned):
        return []
    # With ``[field_defaults] sanitize = true``, every unset field keeps the old
    # behavior, so the domain needs no migration.
    if _domain_sanitize_default(domain):
        return []
    sites = _sanitize_reliant_sites(trees)
    if not sites:
        return []
    return [
        UpgradeFinding(
            code="SANITIZE_DEFAULT_CHANGED",
            level="info",
            title=f"{len(sites)} String/Text field(s) relying on the old sanitize default",
            detail=(
                f"{_SANITIZE_DEFAULT_RELEASE} flipped the String/Text `sanitize` "
                "default from True to False: a field declared without an explicit "
                "`sanitize=` kwarg no longer runs `bleach.clean()`, so the stored "
                "value is now the raw input. Fields that relied on the old default "
                # The detail lists every site, because it is the migration
                # checklist, and a site left off it gets no review.
                f"are at: {', '.join(sorted(sites))}."
            ),
            remediation=(
                "Sanitization is a display-layer concern, so the real fix is to "
                "encode output where these values are rendered as HTML. To restore "
                "the previous behavior across the domain instead, set "
                "`[field_defaults] sanitize = true`; to restore it for one field, "
                "pass `sanitize=True` on that field."
            ),
        )
    ]


_DETECTORS: tuple[Detector, ...] = (
    _detect_raw_sql,
    _detect_custom_middleware,
    _detect_queue_status,
    _detect_default_sanitize,
)


def run_opportunity_checks(domain: Domain, pinned_version: str) -> list[UpgradeFinding]:
    """Run every opportunity detector against a domain's source.

    An opportunity is a place where the domain's source builds its own version
    of a capability that the framework ships. Each detector matches on the
    structure of the source: imports, call shapes, class shapes and literal
    choices. A detector reports an opportunity only when the release of its
    capability is at or below *pinned_version*. The default-sanitize detector is
    the exception. It reports the sites that relied on the old ``sanitize``
    default, once *pinned_version* reaches the release that changed it.

    Findings come in detector order, so the same source and version give the same
    report on every run. When a detector raises, the other detectors still run.
    The report then holds a ``CHECK_FAILED`` warning for the failed detector.
    """
    return _run_detectors(
        list(SourceProvider(domain).iter_trees()), domain, pinned_version
    )


class _ConfigFile:
    """The configuration that a domain in ``folder`` reads from its config file."""

    def __init__(self, folder: str) -> None:
        self._folder = folder

    @cached_property
    def config(self) -> Config2:
        return Config2.load_from_path(self._folder)


def run_source_opportunity_checks(
    trees: list[Tree], folder: str, pinned_version: str
) -> list[UpgradeFinding]:
    """Run every opportunity detector against ``trees``, for a domain that does not load.

    Each site has the name that ``trees`` gives its module. The detectors read the
    configuration from the config file that a domain in ``folder`` would read.
    """
    return _run_detectors(trees, _ConfigFile(folder), pinned_version)


def _run_detectors(
    trees: list[Tree], domain: Configured, pinned_version: str
) -> list[UpgradeFinding]:
    pinned = parse_version(pinned_version)

    findings: list[UpgradeFinding] = []
    for detector in _DETECTORS:
        try:
            findings.extend(detector(trees, pinned, domain))
        except Exception as exc:  # noqa: BLE001 - one failing check must not stop the report
            findings.append(
                UpgradeFinding(
                    code="CHECK_FAILED",
                    level="warning",
                    title=f"Opportunity check `{detector.__name__}` did not complete",
                    detail=(
                        f"The check raised {type(exc).__name__}: {exc}. The report "
                        "may be incomplete for this area."
                    ),
                    remediation=(
                        "Re-run with the domain fully configured; report the error "
                        "if it persists."
                    ),
                )
            )
    return findings
