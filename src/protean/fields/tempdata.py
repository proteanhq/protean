"""Trackers that hold an entity's association changes until the next persist."""

from __future__ import annotations

from typing import Any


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

    ``old_value`` holds the last stored child that a replace or a delete leaves
    behind, so the repository can remove its record. It is ``None`` when no stored
    child was replaced or deleted.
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


class AssociationCache(dict[str, HasManyChanges | HasOneChanges]):
    """Map each association field name to its change tracker.

    An association field adds its entry on first use with ``setdefault()``.
    """
