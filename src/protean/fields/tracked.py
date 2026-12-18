"""The list and dict an entity's ``List`` and ``Dict`` fields hold.

An in-place change to one of them, such as ``person.tags.append("a")``, is an
assignment of the changed value to the field. It runs the checks an
assignment runs and marks the entity changed, and when a check fails the
container keeps its value from before the call. A list or dict nested inside
the field's value routes its changes to the same field.

A container that no longer belongs to its field, because the field was
assigned a new value or the container was taken out of the value, behaves as
a built-in ``list`` or ``dict``.
"""

import copy
from collections.abc import Callable, Iterable
from typing import Any, Self, SupportsIndex, override

_Operation = Callable[[Any], Any]


def is_list(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``list`` or a tracked one."""
    return type(value) is list or type(value) is _TrackedList


def is_dict(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``dict`` or a tracked one."""
    return type(value) is dict or type(value) is _TrackedDict


def is_tracked(value: Any) -> bool:
    """Return whether ``value`` is a list or dict bound to a field."""
    return isinstance(value, _Tracked)


def plain(value: Any, memo: dict[int, Any] | None = None) -> Any:
    """Copy the lists and dicts in ``value`` into built-in ones, sharing every other value.

    ``memo`` maps the id of each list or dict in ``value`` to its copy, so a
    container that appears twice is copied once.
    """
    if not (is_list(value) or is_dict(value)):
        return value
    if memo is None:
        memo = {}
    # The walk keeps its own stack, so deeply nested JSON content does not
    # reach Python's recursion limit.
    pending: list[tuple[Any, Any]] = []

    def copy_of(item: Any) -> Any:
        if not (is_list(item) or is_dict(item)):
            return item
        copied = memo.get(id(item))
        if copied is None:
            copied = [] if is_list(item) else {}
            memo[id(item)] = copied
            pending.append((item, copied))
        return copied

    result = copy_of(value)
    while pending:
        source, copied = pending.pop()
        if isinstance(copied, list):
            copied.extend(copy_of(item) for item in source)
        else:
            copied.update((key, copy_of(item)) for key, item in source.items())
    return result


class _Tracked:
    """The binding of a container to its entity and field."""

    __slots__ = ()

    # The entity and field the container belongs to, and the container that
    # is the field's value. ``_top`` is the container itself at the top level.
    _owner: Any
    _field: str
    _top: Any

    def _bound_to(self, owner: Any, field: str) -> bool:
        return self._owner is owner and self._field == field

    def _change(self, operation: _Operation) -> Any:
        """Run ``operation`` as an assignment of the changed value to the field.

        ``operation`` takes a list or dict and changes it in place with the
        built-in methods. It runs first on a copy of the field's value, which
        goes through the field's assignment. Only when that passes does it run
        on this container, so a failed check leaves the container unchanged.
        Returns what ``operation`` returned on the copy.
        """
        owner = self._owner
        top = self._top
        if owner is None or owner.__dict__.get(self._field) is not top:
            return operation(self)
        memo: dict[int, Any] = {}
        candidate = plain(top, memo)
        target = memo.get(id(self))
        if target is None:
            # The container was taken out of the field's value.
            return operation(self)

        result = operation(target)
        setattr(owner, self._field, candidate)

        # The assignment bound a new container. Running the operation here too
        # keeps each nested container at its new position, so a reference to
        # one stays live after the call.
        operation(self)
        owner.__dict__[self._field] = bind(
            owner.__dict__[self._field], owner, self._field, reuse=top
        )
        return result


def _copy_each(items: Iterable[Any]) -> list[Any]:
    return [plain(item) for item in items]


class _TrackedList(_Tracked, list[Any]):
    """A ``list`` whose in-place changes assign the field that holds it."""

    __slots__ = ("_field", "_owner", "_top")

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        return (list, (list(self),))

    def __copy__(self) -> list[Any]:
        return list(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> list[Any]:
        copied: list[Any] = []
        memo[id(self)] = copied
        copied.extend(copy.deepcopy(item, memo) for item in self)
        return copied

    @override
    def append(self, item: Any) -> None:
        item = plain(item)
        self._change(lambda c: list.append(c, item))

    @override
    def extend(self, items: Iterable[Any]) -> None:
        new = _copy_each(items)
        self._change(lambda c: list.extend(c, new))

    @override
    def insert(self, index: SupportsIndex, item: Any) -> None:
        item = plain(item)
        self._change(lambda c: list.insert(c, index, item))

    @override
    def remove(self, item: Any) -> None:
        self._change(lambda c: list.remove(c, item))

    @override
    def pop(self, index: SupportsIndex = -1) -> Any:
        return self._change(lambda c: list.pop(c, index))

    @override
    def clear(self) -> None:
        self._change(list.clear)

    @override
    def sort(
        self, *, key: Callable[[Any], Any] | None = None, reverse: bool = False
    ) -> None:
        self._change(lambda c: list.sort(c, key=key, reverse=reverse))

    @override
    def reverse(self) -> None:
        self._change(list.reverse)

    @override
    def __iadd__(self, items: Iterable[Any]) -> Self:
        new = _copy_each(items)
        self._change(lambda c: list.extend(c, new))
        return self

    @override
    def __imul__(self, count: SupportsIndex) -> Self:
        self._change(lambda c: list.__imul__(c, count))
        return self

    @override
    def __setitem__(self, index: Any, value: Any) -> None:
        value = _copy_each(value) if isinstance(index, slice) else plain(value)
        self._change(lambda c: list.__setitem__(c, index, value))

    @override
    def __delitem__(self, index: Any) -> None:
        self._change(lambda c: list.__delitem__(c, index))


class _TrackedDict(_Tracked, dict[Any, Any]):
    """A ``dict`` whose in-place changes assign the field that holds it."""

    __slots__ = ("_field", "_owner", "_top")

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        return (dict, (dict(self),))

    def __copy__(self) -> dict[Any, Any]:
        return dict(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[Any, Any]:
        copied: dict[Any, Any] = {}
        memo[id(self)] = copied
        for key, item in self.items():
            copied[copy.deepcopy(key, memo)] = copy.deepcopy(item, memo)
        return copied

    @override
    def __setitem__(self, key: Any, value: Any) -> None:
        value = plain(value)
        self._change(lambda c: dict.__setitem__(c, key, value))

    @override
    def __delitem__(self, key: Any) -> None:
        self._change(lambda c: dict.__delitem__(c, key))

    @override
    def update(self, *args: Any, **kwargs: Any) -> None:
        new = {key: plain(item) for key, item in dict(*args, **kwargs).items()}
        self._change(lambda c: dict.update(c, new))

    @override
    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            default = plain(default)
            self._change(lambda c: dict.setdefault(c, key, default))
        # The value in this container, so a change to a returned list or dict
        # reaches the field.
        return dict.__getitem__(self, key)

    @override
    def pop(self, key: Any, *default: Any) -> Any:
        return self._change(lambda c: dict.pop(c, key, *default))

    @override
    def popitem(self) -> tuple[Any, Any]:
        return self._change(dict.popitem)  # type: ignore[no-any-return]

    @override
    def clear(self) -> None:
        self._change(dict.clear)

    @override
    def __ior__(self, other: Any) -> Self:
        new = {key: plain(item) for key, item in dict(other).items()}
        self._change(lambda c: dict.update(c, new))
        return self


class _Binder:
    """One walk of ``bind`` over a value, with the containers it has built."""

    def __init__(self, owner: Any, field: str) -> None:
        self.owner = owner
        self.field = field
        self.top: Any = None
        # The container built for each list or dict in the value, by id, so a
        # value that appears twice maps to one container.
        self.built: dict[int, Any] = {}
        self.used: set[int] = set()
        self.pending: list[tuple[Any, Any, Any]] = []

    def _reusable(self, old: Any, kind: type[_TrackedList | _TrackedDict]) -> bool:
        return (
            type(old) is kind
            and old._bound_to(self.owner, self.field)
            and id(old) not in self.used
        )

    def container_for(self, item: Any, old: Any) -> Any:
        """Return the container for ``item``, taking ``old`` when it fits."""
        if not (is_list(item) or is_dict(item)):
            return item
        existing = self.built.get(id(item))
        if existing is not None:
            return existing
        kind: type[_TrackedList | _TrackedDict] = (
            _TrackedList if is_list(item) else _TrackedDict
        )
        if self._reusable(old, kind):
            container = old
        else:
            container, old = kind(), None
        self.used.add(id(container))
        self.built[id(item)] = container
        container._owner = self.owner
        container._field = self.field
        container._top = container if self.top is None else self.top
        self.pending.append((container, item, old))
        return container

    def fill(self, container: Any, source: Any, old: Any) -> None:
        """Write the containers for ``source``'s items into ``container``."""
        if isinstance(container, list):
            old_items = list(old) if old is not None else []
            items = [
                self.container_for(item, old_items[i] if i < len(old_items) else None)
                for i, item in enumerate(source)
            ]
            list.__setitem__(container, slice(None), items)
        else:
            old_values = dict(old) if old is not None else {}
            values = {
                key: self.container_for(item, old_values.get(key))
                for key, item in source.items()
            }
            dict.clear(container)
            dict.update(container, values)


def bind(value: Any, owner: Any, field: str, reuse: Any = None) -> Any:
    """Return ``value`` with each list and dict in it bound to ``owner`` and ``field``.

    ``reuse`` is a container bound to the same field, such as the field's value
    before a change. A list or dict in ``reuse`` takes the new contents at the
    same index or key when its kind matches, so a reference to it stays live.
    Every other list or dict becomes a new container. Any other value is
    returned as it is.
    """
    if not (is_list(value) or is_dict(value)):
        return value
    if reuse is not None:
        # A copy, so filling a reused container never changes a value that
        # is still to be read.
        value = plain(value)
    binder = _Binder(owner, field)
    binder.top = binder.container_for(value, reuse)
    # The walk keeps its own stack, so deeply nested JSON content does not
    # reach Python's recursion limit.
    while binder.pending:
        binder.fill(*binder.pending.pop())
    return binder.top


def bind_fields(entity: Any, reuse: dict[str, Any] | None = None) -> None:
    """Bind the list and dict values of ``entity``'s model fields.

    ``reuse`` maps a field name to a container to keep, as ``bind`` does.
    """
    values = entity.__dict__
    for name in type(entity).model_fields:
        value = values.get(name)
        if is_list(value) or is_dict(value):
            values[name] = bind(value, entity, name, reuse.get(name) if reuse else None)
