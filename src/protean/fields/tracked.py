"""The list and dict an entity's ``List`` and ``Dict`` fields hold.

An in-place change to one of them, such as ``person.tags.append("a")``, is an
assignment of the changed value to the field. It runs the checks an
assignment runs and marks the entity changed, and when a check fails the
container keeps its value from before the call. A list or dict nested inside
the field's value routes its changes to the same field.

A container that no longer belongs to its field, because the field was
assigned a new value or the container was taken out of the value, behaves as
a built-in ``list`` or ``dict``.

``freeze`` builds the read-only copies that the fields of a value object, an
event, a command and a query hold.
"""

import copy
import dis
import sys
from collections.abc import Callable, Iterable
from types import FrameType
from typing import Any, Self, SupportsIndex, override

from protean.fields.frozen import FrozenDict, FrozenList, FrozenSet, frozen_with

_Operation = Callable[[Any, Callable[[Any], Any]], Any]


def is_list(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``list``, a tracked one or a read-only one."""
    return type(value) in (list, _TrackedList, FrozenList)


def is_dict(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``dict``, a tracked one or a read-only one."""
    return type(value) in (dict, _TrackedDict, FrozenDict)


def _is_set(value: Any) -> bool:
    return type(value) in (set, FrozenSet)


def is_tracked(value: Any) -> bool:
    """Return whether ``value`` is a list or dict bound to a field."""
    return isinstance(value, _Tracked)


class _Copier:
    """One walk of ``plain`` over a value, with the copies it has made."""

    def __init__(self, memo: dict[int, Any], origin: dict[int, Any] | None) -> None:
        self.memo = memo
        self.origin = origin
        self.pending: list[tuple[Any, Any]] = []

    def copy_of(self, item: Any) -> Any:
        if not (is_list(item) or is_dict(item)):
            return item
        copied = self.memo.get(id(item))
        if copied is None:
            copied = [] if is_list(item) else {}
            self.memo[id(item)] = copied
            if self.origin is not None:
                self.origin[id(copied)] = item
            self.pending.append((item, copied))
        return copied


def plain(
    value: Any,
    memo: dict[int, Any] | None = None,
    origin: dict[int, Any] | None = None,
) -> Any:
    """Copy the lists and dicts in ``value`` into built-in ones, sharing every other value.

    ``memo`` maps the id of each list or dict in ``value`` to its copy, so a
    container that appears twice is copied once. ``origin`` maps the id of
    each copy back to the list or dict it was copied from.
    """
    copier = _Copier({} if memo is None else memo, origin)
    result = copier.copy_of(value)
    # The walk keeps its own stack, so deeply nested JSON content does not
    # reach Python's recursion limit.
    while copier.pending:
        source, copied = copier.pending.pop()
        if isinstance(copied, list):
            copied.extend(map(copier.copy_of, source))
        else:
            copied.update((key, copier.copy_of(item)) for key, item in source.items())
    return result


class _Freezer:
    """One walk of ``freeze`` over a value, with the copies it has made."""

    def __init__(self, message: str) -> None:
        self.message = message
        self.memo: dict[int, Any] = {}
        self.pending: list[tuple[Any, Any]] = []

    def copy_of(self, item: Any) -> Any:
        # One check for the common case, a scalar in a long list.
        if not isinstance(item, (list, dict, set)):
            return item
        if frozen_with(item, self.message):
            return item
        if _is_set(item):
            return FrozenSet(item, self.message)
        if not (is_list(item) or is_dict(item)):
            return item
        copied = self.memo.get(id(item))
        if copied is None:
            # The walk fills it through the built-in methods, which the
            # read-only types leave open.
            copied = (
                FrozenList((), self.message)
                if is_list(item)
                else FrozenDict((), self.message)
            )
            self.memo[id(item)] = copied
            self.pending.append((item, copied))
        return copied


def freeze(value: Any, message: str) -> Any:
    """Copy the lists, dicts and sets in ``value`` into read-only ones, sharing every other value.

    A change to a copy raises ``IncorrectUsageError`` with ``message``. A
    read-only container that already refuses with ``message`` is kept as it
    is. A list or dict that appears twice in ``value`` is copied once. The
    shared values include a tuple, an ``OrderedDict`` and a list inside either.
    """
    freezer = _Freezer(message)
    result = freezer.copy_of(value)
    # The walk keeps its own stack, so deeply nested JSON content does not
    # reach Python's recursion limit.
    while freezer.pending:
        source, copied = freezer.pending.pop()
        if isinstance(copied, list):
            list.extend(copied, map(freezer.copy_of, source))
        else:
            dict.update(
                copied, ((key, freezer.copy_of(item)) for key, item in source.items())
            )
    return result


def freeze_fields(element: Any, message: str) -> None:
    """Replace each model field value of ``element`` with its ``freeze`` copy."""
    values = element.__dict__
    for name in type(element).model_fields:
        if name in values:
            values[name] = freeze(values[name], message)


def _same(value: Any) -> Any:
    return value


def _write_back_site(frame: FrameType) -> tuple[FrameType, int] | None:
    """Return ``frame`` and the offset of the store that ends its augmented assignment.

    Returns ``None`` when ``frame`` is not running an augmented assignment,
    as for a direct ``__iadd__`` call, or when the statement stores the result
    to a local name.
    """
    instructions = dis.get_instructions(frame.f_code)
    for instruction in instructions:
        if instruction.offset == frame.f_lasti:
            break
    else:
        return None
    if instruction.opname != "BINARY_OP":
        return None
    # Python puts the result in place on the stack, then stores it.
    for instruction in instructions:
        if instruction.opname in ("STORE_ATTR", "STORE_SUBSCR"):
            return frame, instruction.offset
        if instruction.opname != "SWAP":
            return None
    return None


class _Tracked:
    """The binding of a container to its entity and field."""

    __slots__ = ()

    # The entity and field the container belongs to, and the container that
    # is the field's value. ``_top`` is the container itself at the top level.
    # An instance built directly, such as by ``type(tags)()``, has none of
    # them set.
    _owner: Any
    _field: str
    _top: Any
    # Set by ``+=``, ``*=`` and ``|=`` after the change passed its checks,
    # when the statement ends by storing the container to an attribute or an
    # item. It holds the frame that runs the statement and the offset of that
    # store, so only that store takes it instead of checking the change again.
    _write_back: tuple[FrameType, int] | None

    def _set_write_back(self, site: tuple[FrameType, int] | None) -> None:
        # The slot is declared on the subclasses, because ``list`` and
        # ``dict`` cannot share a base that declares one.
        object.__setattr__(self, "_write_back", site)

    def _changed_in_place(self, frame: FrameType) -> Self:
        self._set_write_back(_write_back_site(frame))
        return self

    def _take_write_back(self) -> bool:
        """Return whether this store ends a ``+=``, ``*=`` or ``|=`` on the container, and clear it."""
        site = getattr(self, "_write_back", None)
        self._set_write_back(None)
        return site is not None and site[0].f_lasti == site[1]

    def _bound_to(self, owner: Any, field: str) -> bool:
        return getattr(self, "_owner", None) is owner and self._field == field

    def _change(self, operation: _Operation) -> Any:
        """Run ``operation`` as an assignment of the changed value to the field.

        ``operation`` takes a list or dict and a function that prepares a
        value to put in it, and changes the list or dict in place with the
        built-in methods. When this container belongs to its field, the
        operation runs once, on a copy of the field's value, and the copy goes
        through the field's assignment. When the assignment raises, this
        container is unchanged. When it passes, this container and every list
        or dict nested in the field's value take the validated value. Returns
        what ``operation`` returned, with a copied list or dict replaced by
        the one it was copied from.

        A container that no longer belongs to its field runs ``operation`` on
        itself, as a built-in ``list`` or ``dict`` would.
        """
        self._set_write_back(None)
        owner = getattr(self, "_owner", None)
        if owner is None or owner.__dict__.get(self._field) is not self._top:
            return operation(self, _same)
        memo: dict[int, Any] = {}
        origin: dict[int, Any] = {}
        candidate = plain(self._top, memo, origin)
        target = memo.get(id(self))
        if target is None:
            # The container was taken out of the field's value.
            return operation(self, _same)

        # A list or dict from the field's value maps to its copy, so the
        # candidate holds one copy where the field held one container.
        result = operation(target, lambda value: plain(value, memo))
        setattr(owner, self._field, candidate)

        # The assignment bound a new container. Each container of the old
        # value takes the place its copy holds in the candidate, so a
        # reference to one stays live after the call.
        owner.__dict__[self._field] = bind(
            owner.__dict__[self._field],
            owner,
            self._field,
            reuse=candidate,
            origin=origin,
        )
        return origin.get(id(result), result)


class _TrackedList(_Tracked, list[Any]):
    """A ``list`` whose in-place changes assign the field that holds it."""

    __slots__ = ("_field", "_owner", "_top", "_write_back")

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
        self._change(lambda c, prepare: list.append(c, prepare(item)))

    @override
    def extend(self, items: Iterable[Any]) -> None:
        new = list(items)
        self._change(lambda c, prepare: list.extend(c, map(prepare, new)))

    @override
    def insert(self, index: SupportsIndex, item: Any) -> None:
        self._change(lambda c, prepare: list.insert(c, index, prepare(item)))

    @override
    def remove(self, item: Any) -> None:
        self._change(lambda c, prepare: list.remove(c, item))

    @override
    def pop(self, index: SupportsIndex = -1) -> Any:
        return self._change(lambda c, prepare: list.pop(c, index))

    @override
    def clear(self) -> None:
        self._change(lambda c, prepare: list.clear(c))

    @override
    def sort(
        self, *, key: Callable[[Any], Any] | None = None, reverse: bool = False
    ) -> None:
        self._change(lambda c, prepare: list.sort(c, key=key, reverse=reverse))

    @override
    def reverse(self) -> None:
        self._change(lambda c, prepare: list.reverse(c))

    @override
    def __iadd__(self, items: Iterable[Any]) -> Self:
        self.extend(items)
        return self._changed_in_place(sys._getframe(1))

    @override
    def __imul__(self, count: SupportsIndex) -> Self:
        self._change(lambda c, prepare: list.__imul__(c, count))
        return self._changed_in_place(sys._getframe(1))

    @override
    def __setitem__(self, index: Any, value: Any) -> None:
        if isinstance(index, slice):
            new = list(value)
            self._change(
                lambda c, prepare: list.__setitem__(c, index, map(prepare, new))
            )
        elif not _written_back(self, index, value):
            self._change(lambda c, prepare: list.__setitem__(c, index, prepare(value)))

    @override
    def __delitem__(self, index: Any) -> None:
        self._change(lambda c, prepare: list.__delitem__(c, index))


class _TrackedDict(_Tracked, dict[Any, Any]):
    """A ``dict`` whose in-place changes assign the field that holds it."""

    __slots__ = ("_field", "_owner", "_top", "_write_back")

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
        if not _written_back(self, key, value):
            self._change(lambda c, prepare: dict.__setitem__(c, key, prepare(value)))

    @override
    def __delitem__(self, key: Any) -> None:
        self._change(lambda c, prepare: dict.__delitem__(c, key))

    @override
    def update(self, *args: Any, **kwargs: Any) -> None:
        new = dict(*args, **kwargs)
        self._change(
            lambda c, prepare: dict.update(
                c, {key: prepare(item) for key, item in new.items()}
            )
        )

    @override
    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            self._change(lambda c, prepare: dict.setdefault(c, key, prepare(default)))
        # The value in this container, so a change to a returned list or dict
        # reaches the field.
        return dict.__getitem__(self, key)

    @override
    def pop(self, key: Any, *default: Any) -> Any:
        return self._change(lambda c, prepare: dict.pop(c, key, *default))

    @override
    def popitem(self) -> tuple[Any, Any]:
        if not self:
            raise KeyError("popitem(): dictionary is empty")
        # ``dict.popitem`` takes the last key inserted.
        key = next(reversed(self))
        return key, self.pop(key)

    @override
    def clear(self) -> None:
        self._change(lambda c, prepare: dict.clear(c))

    @override
    def __ior__(self, other: Any) -> Self:
        self.update(other)
        return self._changed_in_place(sys._getframe(1))


def _written_back(container: Any, key: Any, value: Any) -> bool:
    """Return whether setting ``key`` to ``value`` ends an augmented assignment.

    ``prefs["n"] |= {...}`` ends by setting the key to the dict already
    there. The ``|=`` call already checked the change, and a second check
    would take the changed value for the value before the change.
    """
    if not (is_tracked(value) and value._take_write_back()):
        return False
    try:
        held = (list if isinstance(container, list) else dict).__getitem__(
            container, key
        )
    except (IndexError, KeyError, TypeError):
        return False
    return held is value


class _Binder:
    """One walk of ``bind`` over a value, with the containers it has built."""

    def __init__(self, owner: Any, field: str, origin: dict[int, Any] | None) -> None:
        self.owner = owner
        self.field = field
        self.origin = origin
        self.top: Any = None
        # The container built for each list or dict in the value, by id, so a
        # value that appears twice maps to one container.
        self.built: dict[int, Any] = {}
        self.used: set[int] = set()
        self.pending: list[tuple[Any, Any, Any]] = []

    def _reusable(self, guide: Any, kind: type[_TrackedList | _TrackedDict]) -> Any:
        """Return the container ``guide`` stands for when it can be reused, or ``None``."""
        old = guide if self.origin is None else self.origin.get(id(guide))
        if (
            type(old) is kind
            and old._bound_to(self.owner, self.field)
            and id(old) not in self.used
        ):
            return old
        return None

    def container_for(self, item: Any, guide: Any) -> Any:
        """Return the container for ``item``, taking the one ``guide`` stands for when it fits."""
        if type(item) is FrozenSet:
            return set(item)
        if not (is_list(item) or is_dict(item)):
            return item
        existing = self.built.get(id(item))
        if existing is not None:
            return existing
        kind: type[_TrackedList | _TrackedDict] = (
            _TrackedList if is_list(item) else _TrackedDict
        )
        container = self._reusable(guide, kind)
        if container is None:
            container, guide = kind(), None
        self.used.add(id(container))
        self.built[id(item)] = container
        container._owner = self.owner
        container._field = self.field
        container._top = container if self.top is None else self.top
        self.pending.append((container, item, guide))
        return container

    def fill(self, container: Any, source: Any, guide: Any) -> None:
        """Write the containers for ``source``'s items into ``container``."""
        if isinstance(container, list):
            guides = list(guide) if guide is not None else []
            items = [
                self.container_for(item, guides[i] if i < len(guides) else None)
                for i, item in enumerate(source)
            ]
            list.__setitem__(container, slice(None), items)
        else:
            guides_by_key = dict(guide) if guide is not None else {}
            values = {
                key: self.container_for(item, guides_by_key.get(key))
                for key, item in source.items()
            }
            dict.clear(container)
            dict.update(container, values)


def bind(
    value: Any,
    owner: Any,
    field: str,
    reuse: Any = None,
    origin: dict[int, Any] | None = None,
) -> Any:
    """Return ``value`` with each list and dict in it bound to ``owner`` and ``field``.

    ``reuse`` is a value laid out as ``value``. A list or dict of ``value``
    takes the container found at the same index or key of ``reuse`` when that
    container is bound to the same field, has the same kind and is not taken
    yet, so a reference to it stays live. With ``origin``, ``reuse`` holds
    copies, and ``origin`` maps each copy's id to the container to take. Every
    other list or dict becomes a new container. A read-only set, ``value``
    itself or one nested in it, becomes a built-in ``set``. Any other value is
    returned as it is.
    """
    if type(value) is FrozenSet:
        return set(value)
    if not (is_list(value) or is_dict(value)):
        return value
    if reuse is not None:
        # A copy, so filling a reused container never changes a value that
        # is still to be read.
        value = plain(value)
    binder = _Binder(owner, field, origin)
    binder.top = binder.container_for(value, reuse)
    # The walk keeps its own stack, so deeply nested JSON content does not
    # reach Python's recursion limit.
    while binder.pending:
        binder.fill(*binder.pending.pop())
    return binder.top


def bind_fields(
    entity: Any,
    reuse: dict[str, Any] | None = None,
    origin: dict[int, Any] | None = None,
) -> None:
    """Bind the list and dict values of ``entity``'s model fields.

    A read-only set value becomes a built-in ``set``.

    ``reuse`` maps a field name to a container to keep, and ``origin`` maps
    copies in ``reuse`` to containers, as ``bind`` does.
    """
    values = entity.__dict__
    for name in type(entity).model_fields:
        value = values.get(name)
        if is_list(value) or is_dict(value) or type(value) is FrozenSet:
            values[name] = bind(
                value, entity, name, reuse.get(name) if reuse else None, origin
            )
