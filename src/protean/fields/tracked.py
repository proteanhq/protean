"""The list, dict and set values that the fields of an entity or a projection hold.

An in-place change to one of them, such as ``person.tags.append("a")``, is an
assignment of the changed value to the field. It runs the checks an
assignment runs and marks the element changed, and when a check fails the
container keeps its value from before the call. A list, dict or set nested
inside the field's value routes its changes to the same field.

A container that no longer belongs to its field, because the field was
assigned a new value or the container was taken out of the value, behaves as
a built-in ``list``, ``dict`` or ``set``.

``freeze`` builds the read-only copies that the fields of a value object, an
event, a command and a query hold.
"""

import copy
import dis
import sys
from collections.abc import Callable, Iterable
from types import CodeType, FrameType
from typing import Any, NamedTuple, Self, SupportsIndex, override

from protean.fields.frozen import FrozenDict, FrozenList, FrozenSet, frozen_with

_Operation = Callable[[Any, Callable[[Any], Any]], Any]


def is_list(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``list``, a tracked one or a read-only one."""
    return type(value) in (list, _TrackedList, FrozenList)


def is_dict(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``dict``, a tracked one or a read-only one."""
    return type(value) in (dict, _TrackedDict, FrozenDict)


def is_set(value: Any) -> bool:
    """Return whether ``value`` is a built-in ``set``, a tracked one or a read-only one."""
    return type(value) in (set, _TrackedSet, FrozenSet)


def _is_container(value: Any) -> bool:
    return is_list(value) or is_dict(value) or is_set(value)


def is_tracked(value: Any) -> bool:
    """Return whether ``value`` is a list, dict or set bound to a field."""
    return isinstance(value, _Tracked)


class _Copier:
    """One walk of ``plain`` over a value, with the copies it has made."""

    def __init__(self, memo: dict[int, Any], origin: dict[int, Any] | None) -> None:
        self.memo = memo
        self.origin = origin
        self.pending: list[tuple[Any, Any]] = []

    def copy_of(self, item: Any) -> Any:
        if not _is_container(item):
            return item
        copied = self.memo.get(id(item))
        if copied is None:
            # A set's items are hashable, so none of them needs a copy.
            whole = is_set(item)
            copied = set(item) if whole else [] if is_list(item) else {}
            self.memo[id(item)] = copied
            if self.origin is not None:
                self.origin[id(copied)] = item
            if not whole:
                self.pending.append((item, copied))
        return copied


def plain(
    value: Any,
    memo: dict[int, Any] | None = None,
    origin: dict[int, Any] | None = None,
) -> Any:
    """Copy the lists, dicts and sets in ``value`` into built-in ones, sharing every other value.

    ``memo`` maps the id of each container in ``value`` to its copy, so a
    container that appears twice is copied once. ``origin`` maps the id of
    each copy back to the container it was copied from.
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
        if is_set(item):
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


class _WriteBackSite(NamedTuple):
    """The store that ends an augmented assignment, in the frame that runs it."""

    # The id, because a reference to the frame would keep the caller's locals
    # alive until the container's next change. A later frame can take the same
    # id, so ``is_running`` compares the code as well.
    frame_id: int
    code: CodeType
    offset: int

    def is_running(self) -> bool:
        """Return whether a caller of this method is at the store."""
        frame: FrameType | None = sys._getframe(1)
        while frame is not None and id(frame) != self.frame_id:
            frame = frame.f_back
        return (
            frame is not None
            and frame.f_code is self.code
            and frame.f_lasti == self.offset
        )


def _write_back_site(frame: FrameType) -> _WriteBackSite | None:
    """Return the store that ends the augmented assignment ``frame`` runs.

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
            return _WriteBackSite(id(frame), frame.f_code, instruction.offset)
        # In a function with many names, ``EXTENDED_ARG`` holds the high bits
        # of the store's name index.
        if instruction.opname not in ("SWAP", "EXTENDED_ARG"):
            return None
    return None


class _Tracked:
    """The binding of a container to its field on an entity or a projection."""

    __slots__ = ()

    # The entity or projection and the field the container belongs to, and the
    # container that is the field's value. ``_top`` is the container itself at
    # the top level. An instance built directly, such as by ``type(tags)()``,
    # has none of them set.
    _owner: Any
    _field: str
    _top: Any
    # Set by an augmented assignment, such as ``+=``, after the change passed
    # its checks, when the statement ends by storing the container to an attribute or an
    # item. Only that store takes it instead of checking the change again.
    _write_back: _WriteBackSite | None

    def _set_write_back(self, site: _WriteBackSite | None) -> None:
        # The slot is declared on the subclasses, because ``list``,
        # ``dict`` and ``set`` cannot share a base that declares one.
        object.__setattr__(self, "_write_back", site)

    def _changed_in_place(self, frame: FrameType) -> Self:
        self._set_write_back(_write_back_site(frame))
        return self

    def _take_write_back(self) -> bool:
        """Return whether this store ends an augmented assignment on the container, and clear it."""
        site = getattr(self, "_write_back", None)
        self._set_write_back(None)
        return site is not None and site.is_running()

    def _bound_to(self, owner: Any, field: str) -> bool:
        return getattr(self, "_owner", None) is owner and self._field == field

    def _change(self, operation: _Operation) -> Any:
        """Run ``operation`` as an assignment of the changed value to the field.

        ``operation`` takes a container and a function that prepares a value
        to put in it, and changes the container in place with the built-in
        methods. When this container belongs to its field, the
        operation runs once, on a copy of the field's value, and the copy goes
        through the field's assignment. When the assignment raises, this
        container is unchanged. When it passes, this container and every
        container nested in the field's value take the validated value.
        Returns what ``operation`` returned, with a copied container replaced
        by the one it was copied from.

        A container that no longer belongs to its field runs ``operation`` on
        itself, as a built-in ``list``, ``dict`` or ``set`` would.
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

        # A container from the field's value maps to its copy, so the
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


def _read(items: Iterable[Any]) -> Iterable[Any]:
    """Return ``items`` as a set when it is one, and as a list otherwise."""
    return items if isinstance(items, (set, frozenset)) else list(items)


class _TrackedSet(_Tracked, set[Any]):
    """A ``set`` whose in-place changes assign the field that holds it."""

    __slots__ = ("_field", "_owner", "_top", "_write_back")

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
    def add(self, item: Any) -> None:
        self._change(lambda c, prepare: set.add(c, item))

    @override
    def remove(self, item: Any) -> None:
        self._change(lambda c, prepare: set.remove(c, item))

    @override
    def discard(self, item: Any) -> None:
        self._change(lambda c, prepare: set.discard(c, item))

    @override
    def pop(self) -> Any:
        if not self:
            raise KeyError("pop from an empty set")
        # ``_change`` works on a copy, which can iterate in another order.
        item = next(iter(self))
        self.remove(item)
        return item

    @override
    def clear(self) -> None:
        self._change(lambda c, prepare: set.clear(c))

    @override
    def update(self, *others: Iterable[Any]) -> None:
        new = [_read(other) for other in others]
        self._change(lambda c, prepare: set.update(c, *new))

    @override
    def intersection_update(self, *others: Iterable[Any]) -> None:
        kept = [_read(other) for other in others]
        self._change(lambda c, prepare: set.intersection_update(c, *kept))

    @override
    def difference_update(self, *others: Iterable[Any]) -> None:
        dropped = [_read(other) for other in others]
        self._change(lambda c, prepare: set.difference_update(c, *dropped))

    @override
    def symmetric_difference_update(self, other: Iterable[Any]) -> None:
        toggled = _read(other)
        self._change(lambda c, prepare: set.symmetric_difference_update(c, toggled))

    @override
    def __ior__(self, other: Any) -> Self:
        if not isinstance(other, (set, frozenset)):
            return NotImplemented
        self.update(other)
        return self._changed_in_place(sys._getframe(1))

    @override
    def __iand__(self, other: Any) -> Self:
        if not isinstance(other, (set, frozenset)):
            return NotImplemented
        self.intersection_update(other)
        return self._changed_in_place(sys._getframe(1))

    @override
    def __isub__(self, other: Any) -> Self:
        if not isinstance(other, (set, frozenset)):
            return NotImplemented
        self.difference_update(other)
        return self._changed_in_place(sys._getframe(1))

    @override
    def __ixor__(self, other: Any) -> Self:
        if not isinstance(other, (set, frozenset)):
            return NotImplemented
        self.symmetric_difference_update(other)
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


def _is_same_item(held: Any, new: Any) -> bool:
    """Return whether ``held`` is ``new``, or has its type, value and printed form.

    ``0.0`` equals ``-0.0`` and ``1`` equals ``True``, so equality alone would
    keep an item that the field's validation replaced. Two items count as
    different when their ``repr`` raises, because the assignment has already
    passed and the call must not fail after it.
    """
    if held is new:
        return True
    if type(held) is not type(new) or held != new:
        return False
    try:
        return repr(held) == repr(new)
    except Exception:  # noqa: BLE001 - a user's ``__repr__`` can raise anything
        return False


def _refill_set(container: set[Any], source: Iterable[Any]) -> None:
    """Make ``container`` hold the items of ``source``, moving no item it already holds.

    Refilling the whole set can change its order, and a loop over the set would
    then skip or repeat items with no error.
    """
    new = {item: item for item in source}
    replaced = [
        item
        for item in container
        if item not in new or not _is_same_item(item, new[item])
    ]
    # ``set.difference_update`` can reorder the set even when it removes nothing.
    for item in replaced:
        set.discard(container, item)
    for item in source:
        if item not in container:
            set.add(container, item)


type _TrackedKind = type[_TrackedList | _TrackedDict | _TrackedSet]


def _tracked_kind(value: Any) -> _TrackedKind:
    """Return the tracked type for ``value``, a list, a dict or a set."""
    if is_list(value):
        return _TrackedList
    return _TrackedDict if is_dict(value) else _TrackedSet


class _Binder:
    """One walk of ``bind`` over a value, with the containers it has built."""

    def __init__(self, owner: Any, field: str, origin: dict[int, Any] | None) -> None:
        self.owner = owner
        self.field = field
        self.origin = origin
        self.top: Any = None
        # The container built for each list, dict or set in the value, by id,
        # so a value that appears twice maps to one container.
        self.built: dict[int, Any] = {}
        self.used: set[int] = set()
        self.pending: list[tuple[Any, Any, Any]] = []

    def _reusable(self, guide: Any, kind: _TrackedKind) -> Any:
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
        if not _is_container(item):
            return item
        existing = self.built.get(id(item))
        if existing is not None:
            return existing
        kind = _tracked_kind(item)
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
        elif isinstance(container, set):
            _refill_set(container, source)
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
    """Return ``value`` with each list, dict and set in it bound to ``owner`` and ``field``.

    ``reuse`` is a value laid out as ``value``. A container of ``value``
    takes the container found at the same index or key of ``reuse`` when that
    container is bound to the same field, has the same kind and is not taken
    yet, so a reference to it stays live. With ``origin``, ``reuse`` holds
    copies, and ``origin`` maps each copy's id to the container to take. Every
    other list, dict or set becomes a new container. Any other value is
    returned as it is.
    """
    if not _is_container(value):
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
    element: Any,
    reuse: dict[str, Any] | None = None,
    origin: dict[int, Any] | None = None,
) -> None:
    """Bind the list, dict and set values of ``element``'s model fields.

    ``reuse`` maps a field name to a container to keep, and ``origin`` maps
    copies in ``reuse`` to containers, as ``bind`` does.
    """
    values = element.__dict__
    for name in type(element).model_fields:
        value = values.get(name)
        if _is_container(value):
            values[name] = bind(
                value, element, name, reuse.get(name) if reuse else None, origin
            )
