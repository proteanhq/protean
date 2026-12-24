"""Source checks for the upgrade that makes a Unit of Work one database transaction."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from protean.ir.analysis.source_provider import SourceProvider

# The HANDLER_PERSISTS_AND_CALLS_OUT diagnostic reads the same constants, so both
# rules match the same calls.
from protean.ir.constants import EXTERNAL_IO_MODULES as _HTTP_MODULES
from protean.ir.constants import EXTERNAL_IO_VERBS as _HTTP_VERBS
from protean.ir.constants import UNAMBIGUOUS_IO_NAMES as _UNAMBIGUOUS_IO

if TYPE_CHECKING:
    from protean.domain import Domain


def _is_unit_of_work(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "UnitOfWork"
    if isinstance(func, ast.Attribute):
        return func.attr == "UnitOfWork"
    return False


def _uow_withs(tree: ast.Module) -> list[ast.With | ast.AsyncWith]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.With | ast.AsyncWith)
        and any(_is_unit_of_work(item.context_expr) for item in node.items)
    ]


def _root_name(node: ast.expr) -> str | None:
    """Return the leftmost plain name of an attribute chain, if there is one.

    ``httpx.post`` gives ``"httpx"``; ``self._client.post`` gives ``"self._client"``
    so an instance attribute can be tracked; ``f().get`` gives ``None``, since
    there is no name to reason about.
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _root_name(node.value)
        return f"{inner}.{node.attr}" if inner else None
    return None


def _http_names(tree: ast.Module) -> set[str]:
    """Return the names in *tree* that refer to an HTTP library or client.

    The imports seed the set, and assignments extend it. So when a dispatcher sets
    ``self._client = httpx.Client()`` in its constructor, the check flags a later
    ``self._client.post(...)``.
    """
    names = _imported_http_names(tree)
    if not names:
        return names

    # Follow assignment chains such as `s = requests.Session()`, then
    # `self._c = s`, then `self._c.post(...)`.
    for _ in range(3):
        if not _propagate_through_assignments(tree, names):
            break

    return names


def _imported_http_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(_http_import_names(node))
        elif isinstance(node, ast.ImportFrom):
            names.update(_http_import_from_names(node))
    return names


def _http_import_names(node: ast.Import) -> list[str]:
    return [
        alias.asname or alias.name.split(".")[0]
        for alias in node.names
        if alias.name.split(".")[0] in _HTTP_MODULES
    ]


def _http_import_from_names(node: ast.ImportFrom) -> list[str]:
    if not node.module or node.module.split(".")[0] not in _HTTP_MODULES:
        return []
    return [alias.asname or alias.name for alias in node.names]


def _propagate_through_assignments(tree: ast.Module, names: set[str]) -> bool:
    """Add to *names* each assignment target bound from a name in *names*.

    Makes one pass over the module and returns whether *names* grew. A name
    added early in the pass already counts for the assignments after it.
    """
    grew = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not _derives_from(node.value, names):
            continue
        for target in node.targets:
            bound = _root_name(target)
            if bound and bound not in names:
                names.add(bound)
                grew = True
    return grew


def _derives_from(source: ast.expr, names: set[str]) -> bool:
    """Return whether *source* is rooted in a name in *names* or an attribute of one.

    A call counts by the callee's root name, falling back to the root of the
    whole expression.
    """
    origin = (
        _root_name(source.func) if isinstance(source, ast.Call) else None
    ) or _root_name(source)
    if origin is None:
        return False
    return any(origin == n or origin.startswith(f"{n}.") for n in names)


def _external_io_in(block: ast.AST, http_names: set[str]) -> list[tuple[str, int]]:
    """Return the label and line of each external I/O call inside *block*.

    The walk skips a nested ``UnitOfWork`` block, because that block reports its
    own calls.
    """
    found: list[tuple[str, int]] = []

    def visit(node: ast.AST) -> None:
        # The loop inspects only children. *block* is never its own child, so the
        # walk skips each nested Unit of Work and still covers *block*.
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.With | ast.AsyncWith) and any(
                _is_unit_of_work(i.context_expr) for i in child.items
            ):
                continue
            if isinstance(child, ast.Call):
                label = _io_label(child, http_names)
                if label:
                    found.append((label, child.lineno))
            visit(child)

    visit(block)
    return found


def _io_label(node: ast.Call, http_names: set[str]) -> str | None:
    """Return a label for *node* when it is an external I/O call, else ``None``.

    A verb counts only on a receiver that an HTTP import binds. A match on the
    bare verb would flag ``repository_for(Order).get(id)``, the most common call
    inside a Unit of Work.
    """
    func = node.func
    if isinstance(func, ast.Attribute):
        receiver = _root_name(func.value)
        if (
            func.attr in _HTTP_VERBS
            and receiver
            and any(receiver == n or receiver.startswith(f"{n}.") for n in http_names)
        ):
            return f"{receiver}.{func.attr}()"
        if func.attr in _UNAMBIGUOUS_IO:
            return f"{func.attr}()"
    elif isinstance(func, ast.Name):
        if func.id in _UNAMBIGUOUS_IO:
            return f"{func.id}()"
        # HTTP libraries also export names that do no I/O, such as
        # `urllib.parse.urlencode` and `urljoin`. They also export constructors
        # that only build a client, such as `Session`. So an imported name counts
        # only when it is also a verb.
        if func.id in http_names and func.id in _HTTP_VERBS:
            return f"{func.id}()"
    return None


def _lexically_nested(tree: ast.Module) -> list[int]:
    nested: list[int] = []
    for block in _uow_withs(tree):
        for node in ast.walk(block):
            if node is block:
                continue
            if isinstance(node, ast.With | ast.AsyncWith) and any(
                _is_unit_of_work(i.context_expr) for i in node.items
            ):
                nested.append(node.lineno)
    return nested


def scan_domain_source(domain: Domain) -> tuple[list[str], list[str], int]:
    """Find Unit of Work nesting and external I/O calls in a domain's source.

    A nested Unit of Work of the same domain joins the outermost transaction and
    gets no savepoint. An inner rollback then rolls back the whole transaction. One
    of another domain raises ``TransactionError``. This module does not
    import the diagnostics layer that reads its output. The caller reports the
    sites. A reported site may need no change. The scan finds only lexical nesting,
    so it misses a Unit of Work opened in a called function.

    Returns:
        The nested Unit of Work blocks as ``module:line``, the external I/O calls
        inside a block as ``module:line (label)``, and the count of Unit of Work
        blocks.
    """
    provider = SourceProvider(domain)
    nested: list[str] = []
    io: list[str] = []
    total = 0

    for module_name, tree in provider.iter_trees():
        blocks = _uow_withs(tree)
        if not blocks:
            continue
        total += len(blocks)
        nested.extend(f"{module_name}:{line}" for line in _lexically_nested(tree))
        http_names = _http_names(tree)
        for block in blocks:
            io.extend(
                f"{module_name}:{line} ({label})"
                for label, line in _external_io_in(block, http_names)
            )

    return nested, io, total
