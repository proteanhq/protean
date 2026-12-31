# DatabaseModel

Base class for database models, the schemas that map aggregates to a specific storage technology. Database models are typically auto-generated but can be customized for adapter-specific optimizations.

Bases: `Element`, `OptionsMixin`

Base class for database models.

A database model maps an aggregate, entity or projection to the schema of one kind of database. Protean generates a default database model for every aggregate. Declare one with `@domain.database_model` only to change the mapping, for example the table name or adapter-specific field types.

A subclass must implement `from_entity()`. The default `to_entity()` reads each attribute under its stored name, as `stored_names()` gives it. Override `to_entity()` only when the storage needs its own conversion, as Elasticsearch does for `meta.id`.

A concrete subclass satisfies `DatabaseModelPort`. The port lists the class methods the framework calls on an adapter's model class.

**Meta Options**

| Option            | Type                  | Default  | Description                                                                                                                                                                                                             |
| ----------------- | --------------------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`                | `False`  | When `True`, the class is a base for other database models. A class statement does not register it in a domain.                                                                                                         |
| `database_type`   | `str`                 | `None`   | The database type this model serves, as the `database_type` of a registered database adapter, such as `"sqlite"`. It is not a provider name. `None`: the model serves every database type that has no model of its own. |
| `indexes`         | `tuple` of `RawIndex` | `()`     | Raw SQL indexes, each from `Index.from_sql(...)`, that the adapter of a matching dialect creates on the model's table. A portable `Index` belongs in the `indexes` option of the `part_of` element.                     |
| `part_of`         | `type` or `str`       | Required | The aggregate, entity or projection this model maps, as the class or its name. A name is resolved at `domain.init()`.                                                                                                   |
| `schema_name`     | `str`                 | `None`   | The storage table or collection name. `None` uses the `schema_name` of the `part_of` element.                                                                                                                           |
| `suppress_checks` | `tuple` of `str`      | `()`     | Diagnostic codes that `protean check` does not report for this model.                                                                                                                                                   |

## derive_schema_name

```
derive_schema_name() -> str
```

Return the storage table or collection name.

The name is `meta_.schema_name` when it is set, and the schema name of the `part_of` element otherwise.

Source code in `src/protean/core/database_model.py`

```
@classmethod
def derive_schema_name(cls) -> str:
    """Return the storage table or collection name.

    The name is ``meta_.schema_name`` when it is set, and the schema name of
    the ``part_of`` element otherwise.
    """
    if hasattr(cls.meta_, "schema_name") and cls.meta_.schema_name:
        return cast(str, cls.meta_.schema_name)
    else:
        return cast(str, cls.meta_.part_of.meta_.schema_name)
```

## from_entity

```
from_entity(entity: Any) -> Any
```

Convert an entity, aggregate or projection into a database model instance.

Source code in `src/protean/core/database_model.py`

```
@classmethod
@abstractmethod
def from_entity(cls, entity: Any) -> Any:
    """Convert an entity, aggregate or projection into a database model instance."""
```

## stored_names

```
stored_names() -> dict[str, str]
```

Return the stored name of each attribute the model stores, keyed by domain name.

A field is keyed by its name, and a value object's attribute by `<field>__<attribute>`. A `Reference` that holds one link keys it by `<field>_<linked attribute>`, such as `order_id`, even when `via` on the parent's field names it otherwise. The link of a parent's annotated field with no `via` is keyed `<parent>_id`, whatever the parent's identifier is called. A `Reference` that holds more than one link keys each by the link's own name. A `via` link that Protean adds to the child is keyed by its own name when the child has another field, or stores another attribute, under the default name. A `via` link that the child declares as a field is keyed by that field's name. `_version` has no entry. Each value is the rename the model declares in its adapter's form, else the attribute name. The method opens no connection.

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                  |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | part_of, or the value object of one of its fields, is still a name, which domain.init() resolves, or the model inherits a rename string. A model of an entity that sets database_type also raises before domain.init() when it renames a name that the entity does not have. |
| `ConfigurationError`  | The model declares an attribute, and the adapter of its database_type fails to load or no registered adapter provides that database_type.                                                                                                                                    |

Source code in `src/protean/core/database_model.py`

```
@classmethod
def stored_names(cls) -> dict[str, str]:
    """Return the stored name of each attribute the model stores, keyed by domain name.

    A field is keyed by its name, and a value object's attribute by
    ``<field>__<attribute>``. A ``Reference`` that holds one link keys it by
    ``<field>_<linked attribute>``, such as ``order_id``, even when
    ``via`` on the parent's field names it otherwise. The link of a parent's
    annotated field with no ``via`` is keyed ``<parent>_id``, whatever the
    parent's identifier is called. A ``Reference`` that holds more than one
    link keys each by the link's own name. A ``via`` link that Protean adds
    to the child is keyed by its own name when the child has another field,
    or stores another attribute, under the default name. A ``via`` link that
    the child declares as a field is keyed by that field's name.
    ``_version`` has no entry.
    Each value is the rename the model declares in its adapter's form,
    else the attribute name. The method opens no connection.

    Raises:
        IncorrectUsageError: ``part_of``, or the value object of one of
            its fields, is still a name, which ``domain.init()`` resolves,
            or the model inherits a rename string. A model of an entity
            that sets ``database_type`` also raises before
            ``domain.init()`` when it renames a name that the entity does
            not have.
        ConfigurationError: The model declares an attribute, and the
            adapter of its ``database_type`` fails to load or no
            registered adapter provides that ``database_type``.
    """
    part_of = cls.meta_.part_of
    if isinstance(part_of, str):
        raise IncorrectUsageError(
            f"Database Model `{cls.__name__}` has `part_of` `{part_of}`, "
            f"which `domain.init()` resolves. Call `stored_names()` after "
            f"`domain.init()`."
        )
    unresolved = unresolved_value_objects(part_of)
    if unresolved:
        field_name, value_object_name = next(iter(sorted(unresolved.items())))
        raise IncorrectUsageError(
            f"Database Model `{cls.__name__}` stores "
            f"`{part_of.__name__}.{field_name}`, whose value object "
            f"`{value_object_name}` `domain.init()` resolves. Call "
            f"`stored_names()` after `domain.init()`."
        )
    renames = _model_renames(cls)
    return {
        key: renames.get(key, entry.attribute)
        for key, entry in _stored_name_entries(part_of).items()
    }
```

## to_entity

```
to_entity(item: Any) -> BaseEntity | BaseProjection
```

Convert a storage record into an instance of the `part_of` element.

An adapter that needs storage-specific handling, such as reading the Elasticsearch `meta.id`, overrides the whole method.

Source code in `src/protean/core/database_model.py`

```
@classmethod
def to_entity(cls, item: Any) -> "BaseEntity | BaseProjection":
    """Convert a storage record into an instance of the ``part_of`` element.

    An adapter that needs storage-specific handling, such as reading the
    Elasticsearch ``meta.id``, overrides the whole method.
    """
    item_dict: dict[str, Any] = {}
    names = _query_names(cls)
    for name in names.names.values():
        if not name.is_path and not name.field.computed:
            item_dict[name.python_name] = cls._get_value(item, name.stored)

    def read(path: str) -> Any:
        return cls._get_value(item, names.stored_name(path))

    for field_name, field_obj in value_object_fields(cls.meta_.part_of).items():
        if not field_obj.computed:
            item_dict[field_name] = value_object_from_columns(field_obj, read)
    return cast(
        "BaseEntity | BaseProjection",
        build_from_dict(cls.meta_.part_of, item_dict, rebuild=True),
    )
```

## to_records

```
to_records(items: list[Any], fields: list[str]) -> list[Record]
```

Build read-only `Record` objects that hold only the selected fields.

QuerySet.only calls it. It builds no domain entities, so no validation or invariant runs. An adapter with storage-specific record access overrides it.

| PARAMETER | DESCRIPTION                                                                                                      |
| --------- | ---------------------------------------------------------------------------------------------------------------- |
| `items`   | The raw storage records the adapter's filter returned. **TYPE:** `list[Any]`                                     |
| `fields`  | Domain names to read, such as status or ship\_\_city. Each Record is keyed by these names. **TYPE:** `list[str]` |

| RETURNS        | DESCRIPTION                                 |
| -------------- | ------------------------------------------- |
| `list[Record]` | One Record per item, in the order of items. |

Source code in `src/protean/core/database_model.py`

```
@classmethod
def to_records(cls, items: list[Any], fields: list[str]) -> list[Record]:
    """Build read-only ``Record`` objects that hold only the selected fields.

    [`QuerySet.only`][protean.core.queryset.QuerySet.only] calls it. It
    builds no domain entities, so no validation or invariant runs. An
    adapter with storage-specific record access overrides it.

    Args:
        items: The raw storage records the adapter's ``filter`` returned.
        fields: Domain names to read, such as ``status`` or
            ``ship__city``. Each ``Record`` is keyed by these names.

    Returns:
        One ``Record`` per item, in the order of ``items``.
    """
    names = _query_names(cls)
    entity_name = cls.meta_.part_of.__name__
    # Resolved once for the whole batch.
    resolved = [(key, names.stored_name(key)) for key in fields]
    # This path skips entity construction, so it converts the identity
    # with ``identity_value``, the rule the repository's ``get`` uses.
    id_f = id_field(cls.meta_.part_of)
    id_name = id_f.field_name if id_f is not None else None
    records = []
    for item in items:
        data = {}
        for key, source in resolved:
            value = cls._get_value(item, source)
            if key == id_name and id_f is not None:
                value = identity_value(id_f, value)
            data[key] = value
        records.append(Record(entity_name, data))
    return records
```
