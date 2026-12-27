"""Trackers that hold an entity's association changes until the next persist."""

from __future__ import annotations

from typing import Any

from protean.utils.reflection import _ID_FIELD_NAME


class HasManyChanges:
    """Track a HasMany field's pending child changes.

    Each dict maps the ``child_key`` of a child entity to the child entity.
    """

    __slots__ = ("added", "removed", "updated")

    def __init__(self) -> None:
        self.added: dict[Any, Any] = {}
        self.updated: dict[Any, Any] = {}
        self.removed: dict[Any, Any] = {}

    def clear(self) -> None:
        """Discard every tracked change."""
        self.added = {}
        self.updated = {}
        self.removed = {}

    def rekey(self) -> None:
        """Key each tracked child by its ``child_key`` now.

        Call it before a lookup. A child can get its identity after it was
        tracked, and a copied tracker holds other child objects.
        """
        self.added = _by_key(self.added)
        self.updated = _by_key(self.updated)
        self.removed = _by_key(self.removed)

    def copy(self) -> HasManyChanges:
        """Return a copy that later changes to this tracker do not affect."""
        other = HasManyChanges()
        other.added = dict(self.added)
        other.updated = dict(self.updated)
        other.removed = dict(self.removed)
        return other


class HasOneChanges:
    """Track the pending change on a HasOne field.

    ``change`` holds one of these values:

    - ``"ADDED"``: a child was associated, and no stored child was replaced.
    - ``"UPDATED"``: a stored child was replaced, or the associated child was
      modified.
    - ``"DELETED"``: a stored child was removed.
    - ``None``: no change is pending.

    ``old_value`` holds the child stored at the last save that the field no longer
    holds, so the repository can remove its record. Otherwise it is ``None``.
    """

    __slots__ = ("change", "old_value")

    def __init__(self) -> None:
        self.change: str | None = None
        self.old_value: Any = None

    def clear(self) -> None:
        """Clear the pending change and the old value."""
        self.change = None
        self.old_value = None

    def copy(self) -> HasOneChanges:
        """Return a copy that later changes to this tracker do not affect."""
        other = HasOneChanges()
        other.change = self.change
        other.old_value = self.old_value
        return other


def _merge_has_many(older: HasManyChanges, newer: HasManyChanges) -> HasManyChanges:
    """Return one tracker that holds the changes of ``older`` and then ``newer``.

    Each child entity must carry the flags it had before ``older`` was saved.
    The result keys each child by its ``child_key`` now, because a new child can
    get its identity after it was tracked.
    A child that ``older`` added and ``newer`` removed leaves ``added``, unless
    ``newer`` added it again. It leaves ``removed`` unless it is persisted,
    such as a stored child moved from another field.
    A stored child that ``older`` removed and ``newer`` added back is in neither
    ``added`` nor ``removed``, and is marked changed.
    """
    older_added, newer_added = _by_key(older.added), _by_key(newer.added)
    newer_removed = _by_key(newer.removed)

    merged = HasManyChanges()
    merged.added = {**older_added, **newer_added}
    # The child ``older`` removed is the stored one. The child ``newer`` removed
    # under the same key can be an object that replaced it.
    merged.removed = {**newer_removed, **_by_key(older.removed)}
    # An added or removed child is written from ``added`` or ``removed``, so
    # an update of it would write the row twice or update a deleted row.
    merged.updated = {
        key: item
        for key, item in {
            **_by_key(older.updated),
            **_by_key(newer.updated),
        }.items()
        if key not in newer_removed and key not in merged.added
    }
    for key in newer_removed.keys() & older_added.keys():
        if key not in newer_added:
            del merged.added[key]
        if not merged.removed[key].state_.is_persisted:
            del merged.removed[key]
    for key in merged.removed.keys() & newer_added.keys():
        child = newer_added[key]
        if child.state_.is_persisted:
            del merged.removed[key]
            del merged.added[key]
            # An edit made while the child was destroyed left no changed flag.
            child.state_.mark_changed()
    return merged


def _by_key(children: dict[Any, Any]) -> dict[Any, Any]:
    return {child_key(child): child for child in children.values()}


def child_key(child: Any) -> Any:
    """Return what tells ``child`` apart from the other children of its parent.

    The key is the child's identity, or one for the object itself while the
    identity is ``None``.
    """
    identity = _identity(child)
    return identity if identity is not None else ("unsaved", id(child))


def _merge_has_one(
    older: HasOneChanges, newer: HasOneChanges, value: Any
) -> HasOneChanges:
    """Return one tracker that holds the change of ``older`` and then ``newer``.

    ``value`` is the child the field holds now. Each child must carry the
    flags it had before ``older`` was saved. The stored child is the first
    replaced child, of ``older`` and then ``newer``, that is persisted. An
    update in place records no replaced child.
    """
    if newer.change is None:
        return older.copy()

    merged = HasOneChanges()
    stored = next(
        (
            child
            for child in (older.old_value, newer.old_value)
            if child is not None and child.state_.is_persisted
        ),
        None,
    )
    if value is None:
        merged.change = "DELETED" if stored is not None else None
        merged.old_value = stored
    elif stored is not None and _identity(stored) == _identity(value):
        merged.change = "UPDATED" if value.state_.is_changed else None
    elif stored is not None:
        merged.change = "UPDATED"
        merged.old_value = stored
    else:
        merged.change = "UPDATED" if value.state_.is_persisted else "ADDED"
    return merged


def _identity(entity: Any) -> Any:
    return getattr(entity, getattr(entity, _ID_FIELD_NAME))


class AssociationCache(dict[str, HasManyChanges | HasOneChanges]):
    """Map each association field name to its change tracker.

    An association field adds its entry on first use with ``setdefault()``.
    """
