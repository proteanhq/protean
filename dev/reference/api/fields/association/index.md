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

The parent's `_temp_cache` records the change as `ADDED`, `UPDATED` or `DELETED`. The repository reads this record to decide what to persist. Replacing or removing a stored child also records that child for deletion. The save keeps the child's row when another field of the same parent holds the child. It also keeps the row when the save has stored the child under another parent in the same aggregate, and the child no longer holds its link to this parent. A later replacement leaves the recorded child in place. A new object that carries the stored child's identity replaces the stored child and the entities enclosed in it, also when `None` is assigned in between. `Repository.add` raises `ValidationError` when another `HasOne` field of the parent still holds the stored child. Assigning a stored, unchanged child back to a stored parent records no change for the child and marks the parent changed. A new parent records a change for it, so the save stores it. Assigning an unsaved child back keeps its pending `ADDED`.

The save that deletes a removed child also deletes the entities stored under it. The aggregate checks its invariants after the assignment. A shallow copy of an entity that has joined an aggregate checks its own invariants. Any other parent that has never joined an aggregate checks only the rules of its child fields. Inside an `@apply` method of an event-sourced aggregate, an assigned child takes the event's time in its unset `on="create"` fields, and in its `on="save"` fields unless the method assigned them in this run.

| PARAMETER  | DESCRIPTION                                                                                                                                                        |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `to_cls`   | The target entity class, or its name. **TYPE:** \`str                                                                                                              |
| `**kwargs` | description, and via: the attribute on the target entity that holds the parent's identifier, in place of <parent>\_<identifier>. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES                | DESCRIPTION                                                                                           |
| --------------------- | ----------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | An assigned child, or a child below it, belongs to an aggregate object that does not hold the parent. |
| `ValidationError`     | An assigned value is not an instance of the target entity.                                            |

Source code in `src/protean/fields/association.py`

```
def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
    refuse_referenced_as(kwargs)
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

| PARAMETER  | DESCRIPTION                                                                                                                                                        |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `to_cls`   | The target entity class, or its name. **TYPE:** \`str                                                                                                              |
| `**kwargs` | description, and via: the attribute on the target entity that holds the parent's identifier, in place of <parent>\_<identifier>. **TYPE:** `Any` **DEFAULT:** `{}` |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                            |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | An assigned list holds one identity twice, or holds another object with the identity of a current child. An assigned child, or a child below it, belongs to an aggregate object that does not hold the parent. The parent is in an event-sourced aggregate, and no @apply method runs. |
| `ValidationError`     | An assigned item is not an instance of the target entity, the field is frozen, or a rule or an invariant fails.                                                                                                                                                                        |

Source code in `src/protean/fields/association.py`

```
def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
    refuse_referenced_as(kwargs)
    super().__init__(**kwargs)

    self._to_cls = to_cls
    self.via: str | None = kwargs.pop("via", None)
    self.change = None

    # An association holds no data of its own, so it is never required or unique.
    self.required = False
    self.unique = False
```

______________________________________________________________________

## Reference

```
Reference(to_cls: str | type, **kwargs: Any)
```

Bases: `FieldCacheMixin`, `Field`

A field that refers to another entity, the reverse side of an association.

The entity holds the referenced entity's identifier in an attribute named `<field>_<identifier field>`, unless a field of the parent links the entity through another name. The attribute is a shadow attribute, or a field the entity declares when the `via` of a parent's field names it.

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
    #: The attribute name that a field of the parent gives the link, in place
    #: of ``<field>_<linked attribute>``.
    self._link_name: str | None = None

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
    default = f"{self.field_name}_{self.linked_attribute}"
    if (
        self._auto_generated
        and default != link
        and self._child_has_attribute(default)
    ):
        return link
    return default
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
