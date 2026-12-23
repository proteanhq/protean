"""The lists, dicts and sets that the fields of an immutable element hold.

A value object, an event, a command and a query refuse assignment to a field
after construction. Their list, dict and set field values are of the types
here: each method or operator that would change one raises
``IncorrectUsageError`` with the message the element's assignment raises, and
the value stays as it was built. A function that writes a built-in's storage
directly, such as ``heapq.heappush(value, item)`` or ``list.append(value,
item)``, still changes the value.
``protean.fields.tracked.freeze`` states which nested values get these types.

Each type subclasses the built-in it stands for, so ``isinstance`` checks,
iteration, comparison and JSON encoding behave as for the built-in. A copy,
from ``copy.copy``, ``copy.deepcopy``, ``pickle`` or a built-in constructor
such as ``list(value)``, is a built-in that accepts changes.
"""

import copy
from collections.abc import Callable, Iterable
from typing import Any, NoReturn, SupportsIndex, override

from protean.exceptions import IncorrectUsageError


class _ReadOnly:
    """The refusal the read-only containers share."""

    __slots__ = ()

    # The message of the ``IncorrectUsageError`` a change raises. The slot is
    # declared on the subclasses, because ``list``, ``dict`` and ``set`` cannot
    # share a base that declares one.
    _message: str

    def _set_message(self, message: str) -> None:
        if hasattr(self, "_message"):
            # A second ``__init__`` call would refill the built-in.
            self._refuse()
        object.__setattr__(self, "_message", message)

    def _refuse(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise IncorrectUsageError(self._message)


class FrozenList(_ReadOnly, list[Any]):
    """A ``list`` that refuses every in-place change."""

    __slots__ = ("_message",)

    def __init__(self, items: Iterable[Any], message: str) -> None:
        self._set_message(message)
        super().__init__(items)

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        # A pickle names the built-in, so an earlier Protean version can load
        # it. ``pickle`` adds the items after it records the list, so a list
        # that contains itself pickles.
        return (list, (), None, iter(self))

    def __copy__(self) -> list[Any]:
        return list(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> list[Any]:
        copied: list[Any] = []
        memo[id(self)] = copied
        # A generator would add a stack frame per level of nesting.
        copied.extend([copy.deepcopy(item, memo) for item in self])
        return copied

    @override
    def append(self, item: Any) -> NoReturn:
        self._refuse()

    @override
    def extend(self, items: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def insert(self, index: SupportsIndex, item: Any) -> NoReturn:
        self._refuse()

    @override
    def remove(self, item: Any) -> NoReturn:
        self._refuse()

    @override
    def pop(self, index: SupportsIndex = -1) -> NoReturn:
        self._refuse()

    @override
    def clear(self) -> NoReturn:
        self._refuse()

    @override
    def sort(
        self, *, key: Callable[[Any], Any] | None = None, reverse: bool = False
    ) -> NoReturn:
        self._refuse()

    @override
    def reverse(self) -> NoReturn:
        self._refuse()

    @override
    def __iadd__(self, items: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def __imul__(self, count: SupportsIndex) -> NoReturn:
        self._refuse()

    @override
    def __setitem__(self, index: Any, value: Any) -> NoReturn:
        self._refuse()

    @override
    def __delitem__(self, index: Any) -> NoReturn:
        self._refuse()


class FrozenDict(_ReadOnly, dict[Any, Any]):
    """A ``dict`` that refuses every in-place change."""

    __slots__ = ("_message",)

    def __init__(self, items: Iterable[Any], message: str) -> None:
        self._set_message(message)
        super().__init__(items)

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        return (dict, (), None, None, iter(self.items()))

    def __copy__(self) -> dict[Any, Any]:
        return dict(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[Any, Any]:
        copied: dict[Any, Any] = {}
        memo[id(self)] = copied
        for key, item in self.items():
            copied[copy.deepcopy(key, memo)] = copy.deepcopy(item, memo)
        return copied

    @override
    @classmethod
    def fromkeys(cls, keys: Iterable[Any], value: Any = None) -> dict[Any, Any]:
        # The inherited method builds an empty instance and fills it in place.
        return dict.fromkeys(keys, value)

    @override
    def __setitem__(self, key: Any, value: Any) -> NoReturn:
        self._refuse()

    @override
    def __delitem__(self, key: Any) -> NoReturn:
        self._refuse()

    @override
    def update(self, *args: Any, **kwargs: Any) -> NoReturn:
        self._refuse()

    @override
    def setdefault(self, key: Any, default: Any = None) -> NoReturn:
        self._refuse()

    @override
    def pop(self, key: Any, *default: Any) -> NoReturn:
        self._refuse()

    @override
    def popitem(self) -> NoReturn:
        self._refuse()

    @override
    def clear(self) -> NoReturn:
        self._refuse()

    @override
    def __ior__(self, other: Any) -> NoReturn:
        self._refuse()


class FrozenSet(_ReadOnly, set[Any]):
    """A ``set`` that refuses every in-place change.

    It stays unhashable, as a ``set`` is, so a value object holding one hashes
    as before.
    """

    __slots__ = ("_message",)

    def __init__(self, items: Iterable[Any], message: str) -> None:
        self._set_message(message)
        super().__init__(items)

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        return (set, (list(self),))

    @override
    def __repr__(self) -> str:
        # The inherited text names the subclass.
        return repr(set(self))

    def __copy__(self) -> set[Any]:
        return set(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> set[Any]:
        copied: set[Any] = set()
        memo[id(self)] = copied
        copied.update(copy.deepcopy(item, memo) for item in self)
        return copied

    @override
    def add(self, item: Any) -> NoReturn:
        self._refuse()

    @override
    def discard(self, item: Any) -> NoReturn:
        self._refuse()

    @override
    def remove(self, item: Any) -> NoReturn:
        self._refuse()

    @override
    def pop(self) -> NoReturn:
        self._refuse()

    @override
    def clear(self) -> NoReturn:
        self._refuse()

    @override
    def update(self, *others: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def intersection_update(self, *others: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def difference_update(self, *others: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def symmetric_difference_update(self, other: Iterable[Any]) -> NoReturn:
        self._refuse()

    @override
    def __ior__(self, other: Any) -> NoReturn:
        self._refuse()

    @override
    def __iand__(self, other: Any) -> NoReturn:
        self._refuse()

    @override
    def __isub__(self, other: Any) -> NoReturn:
        self._refuse()

    @override
    def __ixor__(self, other: Any) -> NoReturn:
        self._refuse()


def frozen_with(value: Any, message: str) -> bool:
    """Return whether ``value`` is read-only and refuses changes with ``message``."""
    return isinstance(value, _ReadOnly) and value._message == message
