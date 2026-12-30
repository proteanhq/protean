# Association fields

Fields for establishing relationships between domain elements, connecting entities and aggregates.

See [Association Fields reference](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md) for usage examples.

## HasOne

```
HasOne(to_cls: str | type, **kwargs: Any)
```

Bases: `Association`

A field that holds at most one child entity of an aggregate.

The field takes an object of the target entity and refuses a dict. Assigning `None` removes the child. The child's link field takes the parent's identity.

The parent's `_temp_cache` records the change as `ADDED`, `UPDATED` or `DELETED`. The repository reads this record to decide what to persist. Replacing or removing a stored child also records that child for deletion. The save keeps the child's row when another field of the same parent holds the child. It also keeps the row when the save has stored the child under another parent in the same aggregate, and the child no longer holds its link to this parent. A later replacement leaves the recorded child in place. A new object that carries the stored child's identity replaces the stored child and the entities enclosed in it, also when `None` is assigned in between. Assigning a stored, unchanged child back to a stored parent records no change for the child and marks the parent changed. A new parent records a change for it, so the save stores it. Assigning an unsaved child back keeps its pending `ADDED`.

The save that deletes a removed child also deletes the entities stored under it. The aggregate checks its invariants after the assignment. A shallow copy of an entity that has joined an aggregate checks its own invariants. Any other parent that has never joined an aggregate checks only the rules of its child fields. Inside an `@apply` method of an event-sourced aggregate, an assigned child takes the event's time in its unset `on="create"` fields, and in its `on="save"` fields unless the method assigned them in this run.

| PARAMETER  | DESCRIPTION                                                                                                                                                                       |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `to_cls`   | The target entity class, or its name. **TYPE:** \`str                                                                                                                             |
| `**kwargs` | description, referenced_as, and via: the attribute on the target entity that holds the parent's identifier, in place of <parent>\_<identifier>. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES                | DESCRIPTION                                                                                           |
| --------------------- | ----------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | An assigned child, or a child below it, belongs to an aggregate object that does not hold the parent. |
| `ValidationError`     | An assigned value is not an instance of the target entity.                                            |

Source code in `src/protean/fields/association.py`

```
def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
    super().__init__(**kwargs)

    self._to_cls = to_cls
    self.via: str | None = kwargs.pop("via", None)
    self.change = None

    # An association holds no data of its own, so it is never required or unique.
    self.required = False
    self.unique = False
```

______________________________________________________________________

## HasMany

```
HasMany(to_cls: str | type, **kwargs: Any)
```

Bases: `Association`

A field that holds the many child entities of an aggregate.

Reading the field returns a list that records its changes. `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` add and remove children. The calls that place or reorder a child raise `NotSupportedError`.

Assigning a list, as in `order.items = [item1, item2]`, replaces the children. It adds each new child, removes each child missing from the list and leaves a child that is in both alone. Each item is an object of the target entity, and the field refuses a dict. Assigning the field the list it holds changes nothing.

| PARAMETER  | DESCRIPTION                                                                                                                                                                       |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `to_cls`   | The target entity class, or its name. **TYPE:** \`str                                                                                                                             |
| `**kwargs` | description, referenced_as, and via: the attribute on the target entity that holds the parent's identifier, in place of <parent>\_<identifier>. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                            |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | An assigned list holds one identity twice, or holds another object with the identity of a current child. An assigned child, or a child below it, belongs to an aggregate object that does not hold the parent. The parent is in an event-sourced aggregate, and no @apply method runs. |
| `ValidationError`     | An assigned item is not an instance of the target entity, the field is frozen, or a rule or an invariant fails.                                                                                                                                                                        |

Source code in `src/protean/fields/association.py`

```
def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
    super().__init__(**kwargs)

    self._to_cls = to_cls
    self.via: str | None = kwargs.pop("via", None)
    self.change = None

    # An association holds no data of its own, so it is never required or unique.
    self.required = False
    self.unique = False
```

### add

```
add(instance: Any, items: Any) -> None
```

Add one or more child entities to the parent.

Available on the parent as `add_<field name>`.

The parent's `_temp_cache` records an entity whose identity is not yet linked as added, unless the add cancels a removal. It records an entity that cancels a removal, and a linked entity that is persisted and changed, as updated. When that linked entity is still recorded as added, the added record takes the new object too. The repository reads this record to decide what to persist.

A new parent can have the identity of a stored parent. When its constructor did not set the field, the first read of the field loads the entities stored under that identity. An entity given under the identity of a loaded one takes its place, and the record holds it as updated when it is stored and as added when it is new.

When the field holds no entity with the identity of a removed one, adding the removed object back before the save cancels its removal. The entity then keeps its row and the entities enclosed in it. A stored copy that no aggregate holds, such as one read through the entity's own repository, cancels the removal when the same entities are stored under both. Any other entity with that identity replaces the removed one, and the removal stays pending. When one call gives the identity of a removed entity twice, the field holds only the last entity given. A field declared with `HasMany` does the same for a stored entity that it does not hold yet.

Each child's link field takes the parent's identity. An empty list removes every current child. The aggregate checks its invariants before and after the change. A shallow copy of an entity that has joined an aggregate checks its own invariants at the same two points. Any other parent that has never joined an aggregate checks only the rules of its child fields, after the change. Inside an `@apply` method of an event-sourced aggregate, each added child takes the event's time in its unset `on="create"` fields, and in its `on="save"` fields unless the method assigned them in this run.

| PARAMETER  | DESCRIPTION                                          |
| ---------- | ---------------------------------------------------- |
| `instance` | The parent entity. **TYPE:** `Any`                   |
| `items`    | The child entity or entities to add. **TYPE:** `Any` |

| RAISES                | DESCRIPTION                                                                                                    |
| --------------------- | -------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | An item, or a child below it, belongs to an aggregate object that does not hold the parent. No item is linked. |
| `ValidationError`     | An item is not an instance of the target entity.                                                               |

Source code in `src/protean/fields/association.py`

```
def add(self, instance: Any, items: Any) -> None:
    """Add one or more child entities to the parent.

    Available on the parent as `add_<field name>`.

    The parent's ``_temp_cache`` records an entity whose identity is not yet
    linked as added, unless the add cancels a removal. It records an entity
    that cancels a removal, and a linked entity that is persisted and changed,
    as updated. When that linked entity is still recorded as added, the added
    record takes the new object too. The repository reads this record to decide
    what to persist.

    A new parent can have the identity of a stored parent. When its constructor
    did not set the field, the first read of the field loads the entities stored
    under that identity. An entity given under the identity of a loaded one
    takes its place, and the record holds it as updated when it is stored and as
    added when it is new.

    When the field holds no entity with the identity of a removed one, adding
    the removed object back before the save cancels its removal. The entity then
    keeps its row and the entities enclosed in it. A stored copy that no
    aggregate holds, such as one read through the entity's own repository,
    cancels the removal when the same entities are stored under both. Any other
    entity with that identity replaces the removed one, and the removal stays
    pending.
    When one call gives the identity of a removed entity twice, the field holds
    only the last entity given. A field declared with ``HasMany`` does the same
    for a stored entity that it does not hold yet.

    Each child's link field takes the parent's identity. An empty list removes
    every current child. The aggregate checks its invariants before and after
    the change. A shallow copy of an entity that has joined an aggregate checks
    its own invariants at the same two points. Any other parent that has never
    joined an aggregate checks only the rules of its child fields, after the
    change. Inside an ``@apply`` method of an event-sourced aggregate, each
    added child takes the event's time in its unset ``on="create"`` fields, and
    in its ``on="save"`` fields unless the method assigned them in this run.

    Args:
        instance: The parent entity.
        items: The child entity or entities to add.

    Raises:
        IncorrectUsageError: An item, or a child below it, belongs to an
            aggregate object that does not hold the parent. No item is linked.
        ValidationError: An item is not an instance of the target entity.
    """
    # A copy, because the caller can pass the list this call changes.
    items = list(items) if isinstance(items, list) else [items]
    _check_item_types(self, items)

    super().__set__(instance, items)
    _precheck_root(instance)

    assert self.field_name is not None
    data = getattr(instance, self.field_name)

    instance_id_name = _id_field_name(instance)

    current_keys = [child_key(value) for value in data]

    if len(items) == 0 and len(current_keys) > 0:
        self.remove(instance, data)

    cache = instance._temp_cache.setdefault(self.field_name, HasManyChanges())
    cache.rekey()
    given_once = cache.removed.keys() | _stored_keys(self, items)
    for item in _last_of(items, given_once - set(current_keys)):
        key = child_key(item)
        if key not in current_keys:
            if _cancels_removal(cache, item):
                _link_added(self, instance, item)
            else:
                _record_added(self, instance, cache, item)
            list.append(data, item)
        elif instance.state_.is_new and key not in cache.added:
            _record_over_loaded(self, instance, cache, item)
            _replace_by_identity(data, item)
        elif item.state_.is_persisted and item.state_.is_changed:
            _link_has_many_child(self, instance, item, instance_id_name)
            _record_updated(cache, item)
            _replace_by_identity(data, item)

    _postcheck_root(instance)
```

### remove

```
remove(instance: Any, items: Any) -> None
```

Remove one or more child entities from the parent.

Available on the parent as `remove_<field name>`. The parent's `_temp_cache` records each removed child that was stored, and forgets an added child that was never stored. The save that deletes a removed child also deletes the entities stored under it. The aggregate checks its invariants before and after the change. A shallow copy of an entity that has joined an aggregate checks its own invariants at the same two points. Any other parent that has never joined an aggregate checks only the rules of its child fields, after the change.

| PARAMETER  | DESCRIPTION                                             |
| ---------- | ------------------------------------------------------- |
| `instance` | The parent entity. **TYPE:** `Any`                      |
| `items`    | The child entity or entities to remove. **TYPE:** `Any` |

| RAISES            | DESCRIPTION                                      |
| ----------------- | ------------------------------------------------ |
| `ValidationError` | An item is not an instance of the target entity. |

Source code in `src/protean/fields/association.py`

```
def remove(self, instance: Any, items: Any) -> None:
    """Remove one or more child entities from the parent.

    Available on the parent as ``remove_<field name>``. The parent's
    ``_temp_cache`` records each removed child that was stored, and forgets an
    added child that was never stored. The save that deletes a removed
    child also deletes the entities stored under it. The aggregate checks its
    invariants before and after the change. A shallow copy of an entity that has
    joined an aggregate checks its own invariants at the same two points. Any
    other parent that has never joined an aggregate checks only the rules of its
    child fields, after the change.

    Args:
        instance: The parent entity.
        items: The child entity or entities to remove.

    Raises:
        ValidationError: An item is not an instance of the target entity.
    """
    _precheck_root(instance)

    assert self.field_name is not None
    data = getattr(instance, self.field_name)
    # A copy, because the caller can pass the list this call changes.
    items = list(items) if isinstance(items, list) else [items]
    _check_item_types(self, items)

    # The caller can pass another object with the identity of a held child. The
    # save needs the held one, which knows the entities stored under it.
    current_keys = {child_key(value): value for value in data}
    items = [current_keys.get(child_key(item), item) for item in items]

    cache = instance._temp_cache.setdefault(self.field_name, HasManyChanges())
    cache.rekey()
    removed_keys: set[Any] = set()
    for item in items:
        key = child_key(item)
        # A child passed twice is still in ``current_keys`` the second
        # time, so it would get a delete it may not need.
        if key in removed_keys:
            continue
        if key in cache.added or (key in current_keys and key not in cache.removed):
            _record_removed(cache, item)
            removed_keys.add(key)

    for item in items:
        if child_key(item) in removed_keys:
            _unlink_from_shared_child(self, instance, item)

    if removed_keys:
        children = [item for item in data if child_key(item) not in removed_keys]
        list.__setitem__(data, slice(None), children)

    _postcheck_root(instance)
```

### get

```
get(instance: Any, **kwargs: Any) -> Any
```

Return the one child whose attributes equal `kwargs`.

Available on the parent as `get_one_from_<field name>`.

| PARAMETER  | DESCRIPTION                                                      |
| ---------- | ---------------------------------------------------------------- |
| `instance` | The parent entity. **TYPE:** `Any`                               |
| `**kwargs` | The attribute values to match. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES                | DESCRIPTION                  |
| --------------------- | ---------------------------- |
| `ObjectNotFoundError` | No child matches.            |
| `TooManyObjectsError` | More than one child matches. |

Source code in `src/protean/fields/association.py`

```
def get(self, instance: Any, **kwargs: Any) -> Any:
    """Return the one child whose attributes equal ``kwargs``.

    Available on the parent as ``get_one_from_<field name>``.

    Args:
        instance: The parent entity.
        **kwargs: The attribute values to match.

    Raises:
        ObjectNotFoundError: No child matches.
        TooManyObjectsError: More than one child matches.
    """
    data = self.filter(instance, **kwargs)

    if len(data) == 0:
        raise exceptions.ObjectNotFoundError(
            "No linked entities matching criteria found"
        )

    if len(data) > 1:
        raise exceptions.TooManyObjectsError(
            "Multiple linked entities matching criteria found"
        )

    return data[0]
```

### filter

```
filter(instance: Any, **kwargs: Any) -> list[Any]
```

Return the children whose attributes equal `kwargs`.

Available on the parent as `filter_<field name>`. For a collection field that converts its datetimes to UTC, each `datetime` in the value to match is converted the same way.

| PARAMETER  | DESCRIPTION                                                      |
| ---------- | ---------------------------------------------------------------- |
| `instance` | The parent entity. **TYPE:** `Any`                               |
| `**kwargs` | The attribute values to match. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES            | DESCRIPTION                                                     |
| ----------------- | --------------------------------------------------------------- |
| `ValidationError` | A datetime in the value of such a field is out of range in UTC. |

Source code in `src/protean/fields/association.py`

```
def filter(self, instance: Any, **kwargs: Any) -> list[Any]:
    """Return the children whose attributes equal ``kwargs``.

    Available on the parent as ``filter_<field name>``. For a collection
    field that converts its datetimes to UTC, each ``datetime`` in the value
    to match is converted the same way.

    Args:
        instance: The parent entity.
        **kwargs: The attribute values to match.

    Raises:
        ValidationError: A ``datetime`` in the value of such a field is out
            of range in UTC.
    """
    # ``utc_datetime`` imports ``spec``, which imports this module.
    from .utc_datetime import utc_collection_value  # noqa: PLC0415

    assert self.field_name is not None
    child_fields = fields(self._target_cls)
    kwargs = {
        key: utc_collection_value(child_fields.get(key), key, value)
        for key, value in kwargs.items()
    }
    data = getattr(instance, self.field_name)
    return [
        item
        for item in data
        if all(getattr(item, key) == value for key, value in kwargs.items())
    ]
```

______________________________________________________________________

## Reference

```
Reference(to_cls: str | type, **kwargs: Any)
```

Bases: `FieldCacheMixin`, `Field`

A field that refers to another entity, the reverse side of an association.

The entity holds the referenced entity's identifier in an attribute named `referenced_as` when set, else `<field>_<identifier field>`. The attribute is a shadow attribute, or a field the entity declares when the `via` of a parent's `HasMany` or `HasOne` names it.

Assigning an unsaved entity, whose identifier is `None`, raises `ValueError`. Assigning an object that is not an instance of the resolved `to_cls`, or passing one to the entity's constructor, raises `ValidationError`.

| PARAMETER  | DESCRIPTION                                                   |
| ---------- | ------------------------------------------------------------- |
| `to_cls`   | The target entity class, or its name. **TYPE:** \`str         |
| `**kwargs` | Options passed on to Field. **TYPE:** `Any` **DEFAULT:** `{}` |

Source code in `src/protean/fields/association.py`

```
def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
    super().__init__(**kwargs)
    self._to_cls = to_cls

    self.relation = _ReferenceField(self)
    #: The links to the same parent that other fields of the parent read,
    #: keyed by attribute name. Each holds the parent's identifier.
    self.extra_links: dict[str, _ReferenceField] = {}
    #: The links the child class declares as fields of its own. Each keeps
    #: its declared field, with its type, checks and column.
    self._declared_links: set[str] = set()
    #: The link that an annotated field of the parent with no ``via`` reads.
    #: A database model and a query name it by this name.
    self._annotation_link: str | None = None
```

### to_cls

```
to_cls: str | type
```

Return the target entity class, or its name until the domain resolves it.

### linked_attribute

```
linked_attribute: str
```

Return the name of the target entity's identifier attribute.

`__set_name__()` calls it through `get_attribute_name()` before `to_cls` resolves, and it then returns `"id"`. The attribute name is set again once `to_cls` resolves.

### get_shadow_field

```
get_shadow_field() -> tuple[str | None, _ReferenceField]
```

Return the `(attribute name, shadow field)` pair.

Entity initialization registers the shadow field from it.

Source code in `src/protean/fields/association.py`

```
def get_shadow_field(self) -> "tuple[str | None, _ReferenceField]":
    """Return the ``(attribute name, shadow field)`` pair.

    Entity initialization registers the shadow field from it.
    """
    return (self.attribute_name, self.relation)
```

### link_fields

```
link_fields() -> list[tuple[str, _ReferenceField]]
```

Return the `(attribute name, shadow field)` pair of each link the reference stores.

Source code in `src/protean/fields/association.py`

```
def link_fields(self) -> "list[tuple[str, _ReferenceField]]":
    """Return the ``(attribute name, shadow field)`` pair of each link the reference stores."""
    links = [(name, link) for name, link in self.extra_links.items()]
    if self.attribute_name is not None:
        links.insert(0, (self.attribute_name, self.relation))
    return links
```

### link_key

```
link_key(link: str) -> str
```

Return the domain name of the attribute `link`, which a query and a database model use.

Source code in `src/protean/fields/association.py`

```
def link_key(self, link: str) -> str:
    """Return the domain name of the attribute ``link``, which a query and a database model use."""
    # With two links, the order of the parent's fields decides which one is
    # the reference's own, so each goes by its own name. The link of an
    # annotated field with no ``via`` is ``<parent>_id`` for any identifier,
    # so it does too.
    if self.extra_links or self._annotation_link or link in self._declared_links:
        return link
    return f"{self.field_name}_{self.linked_attribute}"
```

### add_extra_link

```
add_extra_link(owner_cls: type, name: str) -> None
```

Add attribute `name` to `owner_cls` as a further link to the reference's target.

Source code in `src/protean/fields/association.py`

```
def add_extra_link(self, owner_cls: type, name: str) -> None:
    """Add attribute ``name`` to ``owner_cls`` as a further link to the reference's target."""
    link = _ReferenceField(self)
    self.extra_links[name] = link
    self._bind_link(owner_cls, name, link)
```

### link_identifiers

```
link_identifiers(instance: Any) -> list[Any]
```

Return each distinct identifier the links hold, in the order a read of the reference tries them.

Source code in `src/protean/fields/association.py`

```
def link_identifiers(self, instance: Any) -> list[Any]:
    """Return each distinct identifier the links hold, in the order a read of the reference tries them."""
    return self._identifiers_in(instance.__dict__)
```

### drop_parent_if_moved

```
drop_parent_if_moved(instance: Any, before: list[Any]) -> None
```

Drop the linked object of `instance` when its links moved from `before`.

`before` is what `link_identifiers` returned before the change. The object stays while a link holds its identifier and no new identifier comes ahead of it. The next read after a drop resolves the links again.

Source code in `src/protean/fields/association.py`

```
def drop_parent_if_moved(self, instance: Any, before: list[Any]) -> None:
    """Drop the linked object of ``instance`` when its links moved from ``before``.

    ``before`` is what ``link_identifiers`` returned before the change. The
    object stays while a link holds its identifier and no new identifier comes
    ahead of it. The next read after a drop resolves the links again.
    """
    self._drop_unless_first(instance, before, self.link_identifiers(instance))
```

### drop_stale_link

```
drop_stale_link(instance: Any, id_value: Any) -> None
```

Drop the linked object of `instance` when `id_value` names another one.

The next read resolves the link from `id_value`.

Source code in `src/protean/fields/association.py`

```
def drop_stale_link(self, instance: Any, id_value: Any) -> None:
    """Drop the linked object of ``instance`` when ``id_value`` names another one.

    The next read resolves the link from ``id_value``.
    """
    name = self.get_attribute_name()
    self.drop_link_if_changed(instance, name, instance.__dict__.get(name), id_value)
```

### drop_link_if_changed

```
drop_link_if_changed(instance: Any, name: str, before: Any, after: Any) -> None
```

Drop the linked object of `instance` when its link `name` moved from `before` to `after`.

With more than one link, the object stays while a link holds its identifier and no new identifier comes ahead of it. The next read after a drop resolves the links from the stored foreign keys.

Source code in `src/protean/fields/association.py`

```
def drop_link_if_changed(
    self, instance: Any, name: str, before: Any, after: Any
) -> None:
    """Drop the linked object of ``instance`` when its link ``name`` moved from ``before`` to ``after``.

    With more than one link, the object stays while a link holds its identifier
    and no new identifier comes ahead of it. The next read after a drop resolves
    the links from the stored foreign keys.
    """
    if before is None and not self.extra_links:
        return
    self._drop_unless_first(
        instance,
        self._identifiers_in({**instance.__dict__, name: before}),
        self._identifiers_in({**instance.__dict__, name: after}),
    )
```

### as_dict

```
as_dict(value: Any) -> Any
```

Raise `NotImplementedError`.

Source code in `src/protean/fields/association.py`

```
@override
def as_dict(self, value: Any) -> Any:
    """Raise ``NotImplementedError``."""
    raise NotImplementedError
```
