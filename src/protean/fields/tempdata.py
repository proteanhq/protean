"""Trackers that hold an entity's association changes until the next persist."""

from __future__ import annotations

from typing import Any

from protean.utils.reflection import _ID_FIELD_NAME


class HasManyChanges:
    """Track a HasMany field's pending child changes.

    Each dict maps a child entity's identity value to the child entity.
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
    A child that ``older`` added and ``newer`` removed is then new again, so
    the result neither adds nor deletes it.
    """
    merged = HasManyChanges()
    merged.added = {**older.added, **newer.added}
    merged.removed = {**older.removed, **newer.removed}
    merged.updated = {
        identity: item
        for identity, item in {**older.updated, **newer.updated}.items()
        if identity not in newer.removed and identity not in merged.added
    }
    for identity in newer.removed.keys() & older.added.keys():
        if identity not in newer.added:
            del merged.added[identity]
        if not merged.removed[identity].state_.is_persisted:
            del merged.removed[identity]
    return merged


def _merge_has_one(
    older: HasOneChanges, newer: HasOneChanges, value: Any
) -> HasOneChanges:
    """Return one tracker that holds the change of ``older`` and then ``newer``.

    ``value`` is the child the field holds now. Each child must carry the
    flags it had before ``older`` was saved, so the stored child is the first
    old value that is still persisted.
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
