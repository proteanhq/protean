"""Trackers that hold an entity's association changes until the next persist."""

from __future__ import annotations

from typing import Any

from protean.utils.reflection import _ID_FIELD_NAME, association_fields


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
    - ``"UPDATED"``: a stored child was replaced, the associated child was
      modified, or a new parent was given a stored child that it had loaded.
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
    ``newer`` added it again. It leaves ``removed`` unless it has a row, such as
    a stored child moved from another field. A child that ``older`` removed and
    ``newer`` added stays in both, and ``_settle_has_many`` then decides whether
    it keeps its row.
    """
    older_added, newer_added = _by_key(older.added), _by_key(newer.added)
    newer_removed = _by_key(newer.removed)

    merged = HasManyChanges()
    merged.added = {**older_added, **newer_added}
    # The rollback puts back the row of the child that was removed first. A child
    # removed later under the same key can be an object that replaced it.
    merged.removed = {**newer_removed, **_by_key(older.removed)}
    # ``given_children`` returns every child in ``added`` and ``updated``. It must
    # return an added child once, and a removed child not at all.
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
        if not has_row(merged.removed[key]):
            del merged.removed[key]
    return merged


def _settle_has_many(entity: Any, field_name: str, changes: HasManyChanges) -> None:
    """Make ``changes`` agree with the children the field holds after a rollback.

    A held child under a key in ``removed`` moves to ``updated``, when it has a row
    and the same entities stored under it as the removed object. Any other held
    child under a key in ``removed`` or ``added`` is put in ``added``, and the
    removed object stays in ``removed``. An added child that is not held leaves the
    tracker, and so does a removed one that has no row.
    """
    changes.rekey()
    children = entity.state_.fields_cache.get(field_name)
    if children is None:
        children = list(changes.added.values())
    held = {child_key(child): child for child in children}
    changes.added = {key: item for key, item in changes.added.items() if key in held}
    changes.removed = {
        key: item for key, item in changes.removed.items() if has_row(item)
    }
    for key, child in held.items():
        removed = changes.removed.get(key)
        if removed is None and key not in changes.added:
            continue
        changes.updated.pop(key, None)
        if removed is not None and has_row(child) and has_same_rows(child, removed):
            del changes.removed[key]
            changes.added.pop(key, None)
            changes.updated[key] = child
            if child is not removed:
                # The row can hold other values than the copy.
                child.state_._mark_changed()
        else:
            changes.added[key] = child


def has_row(child: Any) -> bool:
    """Return whether ``child`` is stored, by its flags."""
    return child.state_.is_persisted and not child.state_.is_destroyed


def has_same_rows(child: Any, other: Any) -> bool:
    """Return whether the same entities are stored under ``child`` and ``other``.

    The two are objects of one identity. A field that ``child`` has not loaded
    counts as the same.
    """
    if child is other:
        return True
    for name in association_fields(child):
        if name not in child.state_.fields_cache:
            continue
        # The read loads the field. The delete of a child has already loaded it, so
        # a rollback runs no query here.
        getattr(other, name)
        rows, other_rows = stored_children(child, name), stored_children(other, name)
        if rows.keys() != other_rows.keys():
            return False
        if not all(has_same_rows(rows[key], other_rows[key]) for key in rows):
            return False
    return True


def stored_children(entity: Any, field_name: str) -> dict[Any, Any]:
    """Return the children that storage holds under one loaded field of ``entity``.

    A child removed since the last save is included, and an added one is not.
    """
    held = entity.state_.fields_cache.get(field_name)
    changes = entity._temp_cache.get(field_name)
    if isinstance(changes, HasOneChanges):
        if changes.old_value is not None:
            children = [changes.old_value]
        else:
            children = [] if changes.change == "ADDED" else [held]
    elif isinstance(held, list):
        added = _by_key(changes.added) if changes else {}
        children = [child for child in held if child_key(child) not in added]
        children += changes.removed.values() if changes else []
    else:
        children = [held]
    return {
        child_key(child): child
        for child in children
        if child is not None and has_row(child)
    }


def record_row_changes(
    entity: Any,
    field_name: str,
    expected: dict[Any, Any],
    rows: dict[Any, Any],
    *,
    since: int,
) -> None:
    """Record on one loaded field what the next save writes to make its rows match its children.

    ``expected`` holds the stored children that the tracker of the field assumes,
    and ``rows`` holds those that storage has. Both come from ``stored_children``.
    A child that no save after the number ``since`` wrote keeps its record.
    """
    held = entity.state_.fields_cache[field_name]
    if not isinstance(held, list):
        if _any_saved([held, *expected.values(), *rows.values()], since):
            changes = entity._temp_cache.setdefault(field_name, HasOneChanges())
            _record_has_one_row(changes, held, next(iter(rows.values()), None))
        return

    changes = entity._temp_cache.setdefault(field_name, HasManyChanges())
    changes.rekey()
    held_by_key = {child_key(child): child for child in held}
    for key in {**expected, **rows, **held_by_key}:
        row, child = rows.get(key), held_by_key.get(key)
        if _any_saved([row, child, expected.get(key)], since):
            _record_has_many_row(changes, key, child, row)


def rebuild_changes(entity: Any, field_name: str, rows: dict[Any, Any]) -> None:
    """Replace the record of one loaded field with what the next save writes to make ``rows`` match its children.

    ``rows`` holds the children that storage has, from ``stored_children``.
    """
    held = entity.state_.fields_cache[field_name]
    if (changes := entity._temp_cache.get(field_name)) is not None:
        changes.clear()
    children = held if isinstance(held, list) else [held]
    held_by_key = {child_key(child): child for child in children if child is not None}
    for key in {**rows, **held_by_key}:
        row, child = rows.get(key), held_by_key.get(key)
        if row is child and row is not None and not row.state_.is_changed:
            continue
        if isinstance(held, list):
            changes = entity._temp_cache.setdefault(field_name, HasManyChanges())
            _record_has_many_row(changes, key, child, row)
        else:
            changes = entity._temp_cache.setdefault(field_name, HasOneChanges())
            _record_has_one_row(changes, held, next(iter(rows.values()), None))


def _any_saved(children: list[Any], since: int) -> bool:
    """Return whether a save after the number ``since`` wrote one of ``children``."""
    return any(
        child is not None and child.state_.last_save > since for child in children
    )


def _record_has_many_row(
    changes: HasManyChanges, key: Any, child: Any, row: Any
) -> None:
    """Record the change under ``key`` from the stored child ``row`` to the held ``child``. Either can be ``None``."""
    for tracked in (changes.added, changes.updated, changes.removed):
        tracked.pop(key, None)
    if row is not None and row is not child:
        changes.removed[key] = row
    if child is not None:
        # A child with a row that is not under this field was moved to another
        # parent, and an update moves the row back.
        keeps_row = row is child or (row is None and has_row(child))
        (changes.updated if keeps_row else changes.added)[key] = child


def _record_has_one_row(changes: HasOneChanges, child: Any, row: Any) -> None:
    """Record the change from the stored child ``row`` to the held ``child``. Either can be ``None``."""
    changes.old_value = row if row is not child else None
    if child is None:
        changes.change = "DELETED" if row is not None else None
    elif row is None and not has_row(child):
        changes.change = "ADDED"
    else:
        changes.change = "UPDATED"


def given_children(entity: Any, field_name: str) -> list[Any]:
    """Return the children of a field that a pending change records as added or updated.

    A read of the field records nothing, so a child that it loaded is left out.
    """
    changes = entity._temp_cache.get(field_name)
    if isinstance(changes, HasManyChanges):
        return [*changes.added.values(), *changes.updated.values()]
    held = entity.state_.fields_cache.get(field_name)
    return [held] if held is not None and changes and changes.change else []


def only_loaded(entity: Any, field_name: str) -> dict[int, Any]:
    """Return each stored child of a field that no pending change records, by position.

    A field that is not loaded holds no such child.
    """
    held = entity.state_.fields_cache.get(field_name)
    given_ids = {id(child) for child in given_children(entity, field_name)}
    return {
        position: child
        for position, child in enumerate(held if isinstance(held, list) else [held])
        if child is not None and has_row(child) and id(child) not in given_ids
    }


def take_loaded(entity: Any, field_name: str) -> dict[int, Any]:
    """Take the children that ``only_loaded`` finds out of a field, and return them by position."""
    cache = entity.state_.fields_cache
    held = cache.get(field_name)
    loaded = only_loaded(entity, field_name)
    if isinstance(held, list):
        # The list's own calls would record each child as removed.
        list.__setitem__(
            held,
            slice(None),
            [child for position, child in enumerate(held) if position not in loaded],
        )
    elif loaded:
        entity.__dict__[field_name] = cache[field_name] = None
    return loaded


def put_back_loaded(entity: Any, field_name: str, children: dict[int, Any]) -> None:
    """Put back the ``children`` that ``take_loaded`` returned, each at its position.

    A child given to the field since then stays.
    """
    cache = entity.state_.fields_cache
    held = cache.get(field_name)
    if isinstance(held, list):
        keys = {child_key(child) for child in held}
        for position, child in children.items():
            if child_key(child) not in keys:
                list.insert(held, position, child)
    elif held is None:
        entity.__dict__[field_name] = cache[field_name] = children[0]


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
    update in place records no replaced child. A ``value`` that has no row
    replaces the stored child, also under the same identity.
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
    elif (
        stored is not None and _identity(stored) == _identity(value) and has_row(value)
    ):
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
