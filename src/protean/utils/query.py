"""Filter trees, column references and lookup registration for providers."""

import copy
import functools
import inspect
import logging
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast, override

from protean.exceptions import IncorrectUsageError

if TYPE_CHECKING:
    from protean.port.dao import LookupPort

logger = logging.getLogger(__name__)

LookupT = TypeVar("LookupT", bound="type[LookupPort]")


def split_lookup_key(key: str) -> tuple[str, str]:
    """Split a stored filter key, which an adapter receives, into its stored name and lookup name.

    `"age__gte"` gives `("age", "gte")`. A key without `__` gives the lookup
    name `"exact"`. The lookup name follows the last `__`.
    """
    name, separator, lookup_name = key.rpartition("__")
    return (name, lookup_name) if separator else (key, "exact")


def subclasses(cls: type) -> Iterator[type]:
    """Yield `cls` and each of its subclasses, recursively."""
    yield cls
    subclass: type
    for subclass in cls.__subclasses__():
        yield from subclasses(subclass)


class RegisterLookupMixin:
    """Mixin that registers lookup classes on a provider and resolves them by name."""

    class_lookups: ClassVar[dict[str, type["LookupPort"]]]

    @classmethod
    def _get_lookup(cls, lookup_name: str) -> type["LookupPort"] | None:
        return cls.get_lookups().get(lookup_name, None)

    @classmethod
    @functools.cache
    def get_lookups(cls) -> dict[str, type["LookupPort"]]:
        """Return the lookups of this class and its bases.

        A lookup on a subclass overrides a lookup of the same name on a base.
        """
        class_lookups = [
            parent.__dict__.get("class_lookups", {}) for parent in inspect.getmro(cls)
        ]
        return cls.merge_dicts(class_lookups)

    def get_lookup(self, lookup_name: str) -> type["LookupPort"]:
        """Return the lookup class registered under `lookup_name`.

        Raises:
            NotImplementedError: No lookup is registered under `lookup_name`, or
                the registered class does not subclass `LookupPort`. The message
                names the lookup and the provider.
        """
        from protean.port.dao import LookupPort  # noqa: PLC0415

        lookup = self._get_lookup(lookup_name)
        if lookup is None:
            raise NotImplementedError(
                f"Lookup '{lookup_name}' is not registered on {self._describe()}"
            )
        # `issubclass` raises `TypeError`, because `LookupPort` is not
        # runtime-checkable. The MRO of every subclass holds `LookupPort`.
        if LookupPort not in getattr(lookup, "__mro__", ()):
            raise NotImplementedError(
                f"Lookup '{lookup_name}' on {self._describe()} is "
                f"{getattr(lookup, '__name__', lookup)}, which does not subclass LookupPort"
            )

        return lookup

    def _describe(self) -> str:
        name = getattr(self, "name", None)
        cls_name = self.__class__.__name__
        return f"provider '{name}' ({cls_name})" if name else f"provider {cls_name}"

    @staticmethod
    def merge_dicts(
        dicts: list[dict[str, type["LookupPort"]]],
    ) -> dict[str, type["LookupPort"]]:
        """Merge `dicts` into one dict.

        On a shared key, the earlier dict's value takes precedence.
        `merge_dicts([a, b])` keeps the value from `a`.
        """
        merged: dict[str, type[LookupPort]] = {}
        for d in reversed(dicts):
            merged.update(d)
        return merged

    @classmethod
    def _clear_cached_lookups(cls) -> None:
        for subclass in subclasses(cls):
            cast("type[RegisterLookupMixin]", subclass).get_lookups.cache_clear()

    @classmethod
    def register_lookup(
        cls,
        lookup: LookupT,
        lookup_name: str | None = None,
    ) -> LookupT:
        """Register `lookup` on this class and return it.

        The lookup goes under `lookup_name`, or under the lookup's own
        `lookup_name` when `lookup_name` is None.
        """
        name = lookup.lookup_name if lookup_name is None else lookup_name
        if "class_lookups" not in cls.__dict__:
            cls.class_lookups = {}

        cls.class_lookups[name] = lookup
        cls._clear_cached_lookups()

        return lookup

    @classmethod
    def _delist_lookup(
        cls,
        lookup: type["LookupPort"],
        lookup_name: str | None = None,
    ) -> None:
        """Remove `lookup` from this class's lookups.

        Call it only from tests, because it is not thread-safe.
        """
        name = lookup.lookup_name if lookup_name is None else lookup_name
        del cls.class_lookups[name]


class F:
    """Reference to another column of the same row, for use inside ``Q`` lookups.

    A filter compares a column with a literal value or with another column of the
    same row::

        query.filter(retry_count__lt=3)
        query.filter(retry_count__lt=F("max_retries"))

    Only a bare column reference is supported. Arithmetic (``F("a") + 1``),
    function calls (``Lower(F("email"))``), and aggregations are not supported.

    The in-memory and SQLAlchemy adapters support column references. The
    Elasticsearch adapter raises ``NotImplementedError`` for any predicate with a
    column reference.

    Args:
        name: The domain name of the column to compare with, such as
            ``max_retries`` or ``ship__city``.
    """

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    @override
    def __repr__(self) -> str:
        return f"F({self.name!r})"

    @override
    def __eq__(self, other: object) -> bool:
        return isinstance(other, F) and self.name == other.name

    @override
    def __hash__(self) -> int:
        return hash(("F", self.name))


def refuse_f_in_collection(key: str, value: Any) -> None:
    """Raise when the value of the criterion ``key`` is a collection that holds an ``F``.

    The check covers every level of a nested list, tuple, set or mapping.

    Raises:
        IncorrectUsageError: Naming ``key`` and the field the ``F`` names.
    """
    if isinstance(value, Mapping):
        value = value.items()
    elif not isinstance(value, list | tuple | set | frozenset):
        return
    for item in value:
        if isinstance(item, F):
            raise IncorrectUsageError(
                f"The value of `{key}` is a collection that holds `{item!r}`. "
                "An `F` compares one field with another, so pass it as the "
                "whole value of a lookup such as `gt`."
            )
        refuse_f_in_collection(key, item)


class Node:
    """Internal node of a filter tree.

    The node's connector joins its children. Each child is a leaf or another node.

    Args:
        children: Leaves and child nodes. The node keeps a copy of the list.
        connector: The connector that joins the children. When none is given, the
            node uses the class's `default`.
        negated: Whether the node negates its result.
    """

    default = "DEFAULT"

    def __init__(
        self,
        children: list[Any] | None = None,
        connector: str | None = None,
        negated: bool = False,
    ) -> None:
        self.children: list[Any] = children[:] if children else []
        self.connector = connector or self.default
        self.negated = negated

    @classmethod
    def _new_instance(
        cls,
        children: list[Any] | None = None,
        connector: str | None = None,
        negated: bool = False,
    ) -> "Node":
        """Create an instance of `cls` with `Node`'s constructor arguments.

        A subclass such as `Q` has an `__init__` signature that does not extend
        `Node.__init__`. The tree code calls this method in place of `__init__`.
        A subclass with extra setup overrides this method.
        """
        obj = Node(children, connector, negated)
        obj.__class__ = cls
        return obj

    @override
    def __str__(self) -> str:
        template = "(NOT (%s: %s))" if self.negated else "(%s: %s)"
        return template % (self.connector, ", ".join(str(c) for c in self.children))

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    def __deepcopy__(self, memodict: dict[int, Any]) -> "Node":
        obj = Node(connector=self.connector, negated=self.negated)
        obj.__class__ = self.__class__
        obj.children = copy.deepcopy(self.children, memodict)
        return obj

    def __len__(self) -> int:
        return len(self.children)

    def __bool__(self) -> bool:
        return bool(self.children)

    def __contains__(self, other: Any) -> bool:
        return other in self.children

    @override
    def __eq__(self, other: object) -> bool:
        # Returning NotImplemented for an unrelated object lets ``==`` fall back
        # to identity. Reading `other.connector` would raise AttributeError.
        if not isinstance(other, Node):
            return NotImplemented
        return (
            self.__class__ == other.__class__
            and (self.connector, self.negated) == (other.connector, other.negated)
            and self.children == other.children
        )

    def add(self, data: Any, conn_type: str, squash: bool = True) -> Any:
        """Combine `data` into this tree with the connector `conn_type`.

        The tree squashes `data` into itself when it can. With `squash` False, the
        tree appends `data` as a child with no further logic.

        This tree (self) will never be pushed to a child node of the
        combined tree, nor will the connector or negated properties change.

        Returns:
            A node the caller uses in place of `data`, whether or not the tree
            squashed it.
        """
        if data in self.children:
            return data
        if not squash:
            self.children.append(data)
            return data
        if self.connector == conn_type:
            if (
                isinstance(data, Node)
                and not data.negated
                and (data.connector == conn_type or len(data) == 1)
            ):
                # (AB)(CD) equals (ABCD). The connector of a node with one
                # child does not matter. However, for the len(self) == 1
                # case we don't want to do the squashing, as it would alter
                # self.connector.
                self.children.extend(data.children)
                return self
            else:
                self.children.append(data)
                return data
        else:
            obj = self._new_instance(self.children, self.connector, self.negated)
            self.connector = conn_type
            self.children = [obj, data]
            return data

    def negate(self) -> None:
        """Negate the sense of the root connector."""
        self.negated = not self.negated


class Q(Node):
    """Filter condition that combines with other conditions through `&`, `|` and `~`.

    Args:
        *args: Child conditions.
        _connector: The connector that joins the children. When none is given,
            the condition uses `AND`.
        _negated: Whether the condition negates its result.
        **kwargs: Field lookups, such as `age__gte=18`.
    """

    AND = "AND"
    OR = "OR"
    default = AND
    conditional = True

    def __init__(
        self,
        *args: Any,
        _connector: str | None = None,
        _negated: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            children=[*args, *sorted(kwargs.items())],
            connector=_connector,
            negated=_negated,
        )

    def _combine(self, other: "Q", conn: str) -> "Q":
        if not isinstance(other, Q):
            raise TypeError(other)

        if not other:
            return copy.deepcopy(self)
        elif not self:
            return copy.deepcopy(other)

        obj = type(self)()
        obj.connector = conn
        obj.add(self, conn)
        obj.add(other, conn)
        return obj

    def __or__(self, other: "Q") -> "Q":
        return self._combine(other, self.OR)

    def __and__(self, other: "Q") -> "Q":
        return self._combine(other, self.AND)

    def __invert__(self) -> "Q":
        obj = type(self)()
        # Squashing a multi-condition node would turn ``~(a & b)`` into the
        # same tree as ``exclude(a, b)``, which providers read as
        # ``NOT a AND NOT b``. Keep it whole so it negates as one unit. An
        # empty node is not added: ``~Q()`` is already negated, so adding it
        # as a child would make ``~~Q()`` match no record.
        if self:
            obj.add(self, self.AND, squash=len(self) <= 1)
        obj.negate()
        return obj

    def deconstruct(self) -> tuple[str, tuple[Any, ...], dict[str, Any]]:
        """Return the import path, args and kwargs that rebuild this condition."""
        path = f"{self.__class__.__module__}.{self.__class__.__name__}"
        args: tuple[Any, ...] = ()
        kwargs: dict[str, Any] = {}

        if len(self.children) == 1 and not isinstance(self.children[0], Q):
            child = self.children[0]
            kwargs = {child[0]: child[1]}
        else:
            args = tuple(self.children)
            if self.connector != self.default:
                kwargs = {"_connector": self.connector}
        if self.negated:
            kwargs["_negated"] = True
        return path, args, kwargs
