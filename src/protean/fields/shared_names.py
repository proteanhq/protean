"""Find the quoted names in ``type`` statements, and refuse a name that means two classes.

``type Places = list["Address"]`` quotes the name ``Address``. Each quoted name
means the class that the module of its statement binds to it. An element in
another module that uses the statement cannot bind the name to another class.
"""

import ast
import sys
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from typing import (
    Annotated,
    Any,
    ClassVar,
    ForwardRef,
    Literal,
    NamedTuple,
    TypeAliasType,
    get_args,
    get_origin,
    override,
)

from protean.exceptions import IncorrectUsageError
from protean.utils import _fully_qualified_name


class QuotedName(NamedTuple):
    """A name quoted in the value of a ``type`` statement, and the module of the statement."""

    name: str
    statement: str
    module: str


class NameScope(NamedTuple):
    """The names that one class on the using side gives a field.

    ``names`` holds the class body, then the module. It is empty in a scope that
    gives only the names of a function. ``enclosing`` holds the names of the
    function that defines the class.
    """

    module: str
    names: tuple[Mapping[str, Any], ...]
    enclosing: Mapping[str, Any]


def scope_of(
    cls: type, hidden: Collection[str] = (), enclosing: Mapping[str, Any] | None = None
) -> NameScope:
    """Return the scope of ``cls``, without the names in its body that ``hidden`` holds."""
    body = {name: held for name, held in vars(cls).items() if name not in hidden}
    return NameScope(
        cls.__module__, (body, _names_of_module(cls.__module__)), enclosing or {}
    )


def _names_of_module(name: str) -> Mapping[str, Any]:
    module = sys.modules.get(name)
    return vars(module) if module else {}


def quoted_names(aliases: Iterable[TypeAliasType]) -> tuple[QuotedName, ...]:
    """Return each name quoted in the value of one of ``aliases``.

    A statement inside that value counts only when ``aliases`` holds it. A quoted
    text that Python cannot parse gives no name, and neither does a statement that
    its module does not bind under the statement's name, such as one in the body of
    a class or a function.
    """
    return tuple(
        QuotedName(name, alias.__name__, alias.__module__ or "")
        for alias in aliases
        # The value of a statement in a class or a function can quote a local name,
        # and the statement does not say where it stands.
        if _names_of_module(alias.__module__ or "").get(alias.__name__) is alias
        for text in quoted_texts(alias.__value__)
        for name in _names_in_text(text)
    )


def settle_names(
    owner: str,
    field: str,
    quoted: Iterable[QuotedName],
    scopes: Sequence[NameScope],
    registered: Mapping[str, type] | None = None,
) -> dict[str, type]:
    """Return the class that the statement's module binds to each quoted name, for the names that a scope binds to that same class.

    These names are left out of the result:

    - a name that the statement's module binds to no class,
    - a name whose statement is in the module of every scope,
    - a name that the enclosing function of a scope binds to anything else.

    A module that is absent from ``sys.modules`` binds no name. ``registered`` holds
    the registered elements by name, and is read only to find a clash.

    Raises:
        IncorrectUsageError: A scope binds a name to another class than the module
            of its statement does, or no scope binds the name and ``registered``
            holds another class. Two classes with one qualified name give no
            clash. Neither does a name whose statement is in the module of every
            scope. What a function in the module of the statement binds is never
            compared.
    """
    settled: dict[str, type] = {}
    for item in quoted:
        meant = _class_meant(item, scopes)
        if meant is None:
            continue
        bound = list(_bindings(item, scopes))
        for other in bound or [(registered or {}).get(item.name)]:
            if isinstance(other, type) and not is_same_class(other, meant):
                raise _clash(owner, field, item, meant, other)
        if _takes(item, meant, bound, scopes):
            settled[item.name] = meant
    return settled


def _class_meant(item: QuotedName, scopes: Sequence[NameScope]) -> type | None:
    """Return the class that the statement's module binds to the quoted name, or ``None`` when it binds no class or every scope is in that module."""
    if all(scope.module == item.module for scope in scopes):
        return None
    meant = _names_of_module(item.module).get(item.name)
    return meant if isinstance(meant, type) else None


def _takes(
    item: QuotedName, meant: type, bound: list[Any], scopes: Sequence[NameScope]
) -> bool:
    """Return whether a place binds the name to ``meant``, and no function binds it to anything else."""
    enclosed = (scope.enclosing.get(item.name, meant) for scope in scopes)
    return any(held is meant for held in bound) and all(
        held is meant for held in enclosed
    )


def _bindings(item: QuotedName, scopes: Sequence[NameScope]) -> Iterator[Any]:
    """Yield what each place of ``scopes`` binds the quoted name to."""
    for scope in scopes:
        places = list(scope.names)
        # A function in the module of the statement can reuse a name of that module.
        if scope.module != item.module:
            places.append(scope.enclosing)
        yield from (place[item.name] for place in places if item.name in place)


def is_same_class(one: type, other: type) -> bool:
    """Return whether the two are one class or have the same qualified name, as the two versions of a class in a reloaded module do."""
    return one is other or _fully_qualified_name(one) == _fully_qualified_name(other)


def _clash(
    owner: str, field: str, item: QuotedName, meant: type, other: type
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Field `{field}` of `{owner}` uses the `type` statement "
        f"`{item.statement}`, which quotes the name `{item.name}`. The name means "
        f"`{_fully_qualified_name(meant)}` in the module of the statement, and "
        f"`{_fully_qualified_name(other)}` for `{owner}`. Rename one of the two "
        f"classes. After a rename, the module that uses `{item.statement}` must "
        f"import the class that the statement quotes, unless the domain registers "
        f"that class. When the module that uses `{item.statement}` imports "
        f"`{_fully_qualified_name(other)}`, it can instead import that class under "
        f"another name, and import `{item.name}` from `{item.module}`."
    )


def _names_in(annotation: Any) -> list[str]:
    """Return the names that the forward references in ``annotation`` use.

    The names inside one string come back sorted. The names of separate
    union or generic arguments keep the order of the arguments. A quoted
    generic argument is another type expression. A ``Literal`` value and
    ``Annotated`` metadata are not.

    Raises:
        SyntaxError: Python cannot parse the text of a forward reference.
    """
    names: list[str] = []
    for text in quoted_texts(annotation):
        # Pydantic refuses a field annotation that is not an expression when it
        # creates the class. Only the return annotation of a ``@computed``
        # method can fail to parse here.
        names.extend(_parsed_names(text))
    return names


def _names_in_text(text: str) -> list[str]:
    try:
        return _parsed_names(text)
    except SyntaxError:
        # The legal-type check or Pydantic reports the text.
        return []


def _parsed_names(text: str) -> list[str]:
    collector = _TypeNameCollector()
    collector.visit(ast.parse(text, mode="eval"))
    return sorted(collector.names)


def quoted_texts(annotation: Any) -> list[str]:
    """Return the text of each forward reference in ``annotation``, in the order written.

    A ``Literal`` value, ``Annotated`` metadata, the content of a ``ClassVar`` and
    the value of a ``type`` statement are left out.
    """
    if isinstance(annotation, str):
        return [annotation]
    if isinstance(annotation, ForwardRef):
        return [annotation.__forward_arg__]
    args: list[Any] | tuple[Any, ...]
    if isinstance(annotation, list):
        args = annotation
    else:
        origin = get_origin(annotation)
        if origin is Literal or origin is ClassVar:
            return []
        args = get_args(annotation)
        if origin is Annotated:
            args = args[:1]
    return [text for arg in args for text in quoted_texts(arg)]


class _TypeNameCollector(ast.NodeVisitor):
    """Collect names in type positions, including nested string annotations."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    @override
    def visit_Name(self, node: ast.Name) -> None:
        self.names.add(node.id)

    @override
    def visit_Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, str):
            return
        try:
            tree = ast.parse(node.value, mode="eval")
        except SyntaxError:
            # The evaluator reports a string that is not a type expression.
            return
        self.visit(tree)

    @override
    def visit_Call(self, node: ast.Call) -> None:
        # A field factory's arguments are values, not type positions.
        self.visit(node.func)

    @override
    def visit_Subscript(self, node: ast.Subscript) -> None:
        self.visit(node.value)
        kind = (
            node.value.id
            if isinstance(node.value, ast.Name)
            else node.value.attr
            if isinstance(node.value, ast.Attribute)
            else None
        )
        if kind == "Literal":
            return
        if kind == "Annotated":
            if isinstance(node.slice, ast.Tuple):
                if node.slice.elts:
                    self.visit(node.slice.elts[0])
            else:
                self.visit(node.slice)
            return
        self.visit(node.slice)
