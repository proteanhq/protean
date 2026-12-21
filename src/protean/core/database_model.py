"""The database model base class and the factory that registers a database model."""

from abc import abstractmethod
from collections.abc import Callable, Mapping
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, get_args, override

from protean.core.index import validate_model_indexes
from protean.core.queryset import Record
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields.embedded import ValueObject, _ShadowField, stored_columns
from protean.fields.resolved import identity_value, serialize_custom_value
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
)
from protean.utils.container import Element, OptionsMixin
from protean.utils.reflection import (
    attributes,
    declared_fields,
    id_field,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.index import RawIndex
    from protean.core.projection import BaseProjection
    from protean.domain import Domain


class BaseDatabaseModel(Element, OptionsMixin):
    """Base class for database models.

    A database model maps an aggregate, entity or projection to the schema of
    one kind of database. Protean generates a default database model for every
    aggregate. Declare one with ``@domain.database_model`` only to change the
    mapping, for example the table name or adapter-specific field types.

    A subclass must implement ``from_entity()``. The default ``to_entity()``
    maps each attribute back by name, using ``referenced_as`` when it is set.
    Override ``to_entity()`` only when the storage needs its own conversion,
    as Elasticsearch does for ``meta.id``.

    A concrete subclass satisfies ``DatabaseModelPort``. The port lists the
    class methods the framework calls on an adapter's model class.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other database models. A class statement does not register it in a domain. |
    | ``database_type`` | ``str`` | ``None`` | The database type this model serves, as the ``database_type`` of a registered database adapter, such as ``"sqlite"``. It is not a provider name. ``None``: the model serves every database type that has no model of its own. |
    | ``indexes`` | ``tuple`` of ``RawIndex`` | ``()`` | Raw SQL indexes, each from ``Index.from_sql(...)``, that the adapter of a matching dialect creates on the model's table. A portable ``Index`` belongs in the ``indexes`` option of the ``part_of`` element. |
    | ``part_of`` | ``type`` or ``str`` | Required | The aggregate, entity or projection this model maps, as the class or its name. A name is resolved at ``domain.init()``. |
    | ``schema_name`` | ``str`` | ``None`` | The storage table or collection name. ``None`` uses the ``schema_name`` of the ``part_of`` element. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this model. |
    """

    element_type = DomainObjects.DATABASE_MODEL

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            database_type: str | None = None,
            indexes: "tuple[RawIndex, ...]" = (),
            part_of: type | str | None = None,
            schema_name: str | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseDatabaseModel:
            raise NotSupportedError("BaseDatabaseModel cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("database_type", None),
        ("indexes", ()),
        ("part_of", None),
        ("schema_name", None),
        ("suppress_checks", ()),
    ]

    _renamed_options: ClassVar[Mapping[str, str]] = {"database": "database_type"}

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

    @classmethod
    def _entity_to_dict(cls, entity: Any) -> dict[str, Any]:
        """Return the entity's attribute values keyed by storage name.

        A subclass's ``from_entity()`` can call it and post-process the dict.

        Raises:
            IncorrectUsageError: When a value object adds fields that have no
                column.
        """
        return _entity_to_dict(cls, entity)

    @classmethod
    @abstractmethod
    def from_entity(cls, entity: Any) -> Any:
        """Convert an entity, aggregate or projection into a database model instance."""

    @classmethod
    def _get_value(cls, item: Any, key: str) -> Any:
        """Read the value at ``key`` from a storage record.

        ``to_entity()``, ``to_records()`` and the unique-key check in
        ``DAO.save_if_absent()`` read each value through it. The default uses
        ``getattr()``, which suits object records such as SQLAlchemy ORM
        instances. An adapter with another record shape overrides it.
        """
        return getattr(item, key)

    @classmethod
    def to_entity(cls, item: Any) -> "BaseEntity | BaseProjection":
        """Convert a storage record into an instance of the ``part_of`` element.

        An adapter that needs storage-specific handling, such as reading the
        Elasticsearch ``meta.id``, overrides the whole method.
        """
        item_dict: dict[str, Any] = {}
        for attr_name, attr_obj in attributes(cls.meta_.part_of).items():
            if isinstance(attr_obj, _ShadowField):
                continue
            referenced_as = attr_obj.referenced_as
            if referenced_as:
                # ``Field.__set_name__`` sets ``field_name`` on every field
                # ``attributes()`` returns. The ``or attr_name`` fallback only
                # satisfies the ``str | None`` type.
                field_name = attr_obj.field_name or attr_name
                item_dict[field_name] = cls._get_value(item, referenced_as)
            else:
                item_dict[attr_name] = cls._get_value(item, attr_name)
        for field_name, field_obj in value_object_fields(cls.meta_.part_of).items():
            item_dict[field_name] = value_object_from_columns(
                field_obj, partial(cls._get_value, item)
            )
        return cast(
            "BaseEntity | BaseProjection",
            cls.meta_.part_of._rebuild_from_values(**item_dict),
        )

    @classmethod
    def to_records(cls, items: list[Any], fields: list[str]) -> list[Record]:
        """Build read-only ``Record`` objects that hold only the selected fields.

        [`QuerySet.only`][protean.core.queryset.QuerySet.only] calls it. It
        builds no domain entities, so no validation or invariant runs. An
        adapter with storage-specific record access overrides it.

        Args:
            items: The raw storage records the adapter's ``filter`` returned.
            fields: Attribute names to read. Each ``Record`` is keyed by these
                names.

        Returns:
            One ``Record`` per item, in the order of ``items``.
        """
        attrs = attributes(cls.meta_.part_of)
        entity_name = cls.meta_.part_of.__name__
        # Each pair holds the key ``only()`` selected and the storage name to
        # read, resolved once for the whole batch.
        resolved = [
            (attr_name, attrs[attr_name].referenced_as or attr_name)
            for attr_name in fields
        ]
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


def _entity_to_dict(
    model_cls: type["BaseDatabaseModel"], entity: Any
) -> dict[str, Any]:
    """Return the entity's attribute values keyed by storage name.

    A field with ``referenced_as`` is keyed by that name. An embedded value
    object adds one key per stored column. Every adapter's ``from_entity()``
    uses it.

    Raises:
        IncorrectUsageError: When a value object is a subclass of its field's
            declared class and adds fields that have no column.
    """
    part_of = model_cls.meta_.part_of
    item_dict: dict[str, Any] = {}
    for attr_obj in attributes(part_of).values():
        if isinstance(attr_obj, _ShadowField):
            continue
        # ``Field.__set_name__`` sets both names on every field ``attributes()``
        # returns. The asserts fail loudly instead of writing a ``""`` key if
        # that ever breaks.
        assert attr_obj.field_name is not None
        assert attr_obj.attribute_name is not None
        # A ``Custom`` field holds an instance of an application-defined type,
        # and an Enum or ``uuid.UUID`` field holds a member or a ``UUID``. A
        # SQL driver rejects a custom instance or an Enum member on write.
        # Every adapter's ``from_entity`` calls this function. Converting the
        # value here hands every adapter the same plain value. ``to_entity``
        # hands that value back to the field's parser. An identifier keeps the
        # object the entity holds.
        if attr_obj.referenced_as:
            value = getattr(entity, attr_obj.field_name, None)
            key = attr_obj.referenced_as
        else:
            value = getattr(entity, attr_obj.attribute_name, None)
            key = attr_obj.attribute_name
        item_dict[key] = serialize_custom_value(attr_obj, value)
    for field_name, field_obj in value_object_fields(part_of).items():
        item_dict.update(
            value_object_to_columns(field_obj, getattr(entity, field_name, None))
        )
    return item_dict


def value_object_to_columns(field_obj: Any, value: Any) -> dict[str, Any]:
    """Return the stored column values of ``value``, keyed by column name.

    ``field_obj`` is a field that embeds a value object. Every column is
    ``None`` when ``value`` is ``None``. Each value passes through
    ``serialize_custom_value`` with the inner field.

    Raises:
        IncorrectUsageError: ``value`` is a subclass instance with a field that
            has no column.
    """
    embedded = stored_columns(field_obj)
    if value is not None:
        unstored = sorted(set(declared_fields(value)) - set(embedded))
        if unstored:
            raise IncorrectUsageError(
                f"`{field_obj.field_name}` stores the fields of its declared value "
                f"object, and `{type(value).__name__}` adds "
                f"{', '.join(f'`{name}`' for name in unstored)}, which have no "
                f"column. Assign the declared class or declare the field with "
                f"`{type(value).__name__}`."
            )
    columns: dict[str, Any] = {}
    for inner_name, column in embedded.items():
        # ``_build_columns`` names every column.
        assert column.attribute_name is not None
        inner_value = None if value is None else getattr(value, inner_name, None)
        columns[column.attribute_name] = serialize_custom_value(column, inner_value)
    return columns


def value_object_from_columns(
    field_obj: Any, read: Callable[[str], Any]
) -> dict[str, Any] | None:
    """Return the value object's field values read from its stored columns.

    ``read`` returns the stored value of one column name. The result is keyed
    by the value object's field names, and holds every column as stored,
    ``None`` included, so a stored ``None`` does not take the field's default.
    It is ``None`` when every column is ``None`` and
    :func:`loads_empty_as_none` holds for the field.
    """
    values = {
        inner_name: read(column.attribute_name)
        for inner_name, column in stored_columns(field_obj).items()
        if column.attribute_name is not None
    }
    if loads_empty_as_none(field_obj) and all(
        value is None for value in values.values()
    ):
        return None
    return values


def loads_empty_as_none(field_obj: Any) -> bool:
    """Return whether a value object whose columns are all ``None`` loads as ``None``.

    A ``ValueObject`` field and an annotation whose type accepts ``None``, such
    as ``phone: Phone | None``, load as ``None``. An annotation whose type
    refuses ``None``, such as ``phone: Phone`` with or without a default, loads
    a value object whose fields are ``None``.
    """
    if isinstance(field_obj, ValueObject):
        return True
    return type(None) in get_args(field_obj._python_type)


def check_target_takes_database_model(
    model_cls: type[BaseDatabaseModel], location: str
) -> None:
    """Refuse a database model whose target is a projection stored in a cache.

    ``meta_.part_of`` must already be a class.

    Raises:
        IncorrectUsageError: When ``part_of`` is a projection with a cache.
    """
    part_of = model_cls.meta_.part_of
    if part_of.element_type == DomainObjects.PROJECTION and part_of.meta_.cache:
        raise IncorrectUsageError(
            f"Projection `{part_of.__name__}` is stored in cache "
            f"`{part_of.meta_.cache}`, so it has no database model. "
            f"Remove `{model_cls.__name__}` or store the projection in a database.",
            location=location,
        )


def check_database_model_fields(model_cls: type[BaseDatabaseModel]) -> None:
    """Check that every field a database model declares exists on its target.

    ``meta_.part_of`` must already be a class.

    Raises:
        IncorrectUsageError: When the model declares a field that the
            aggregate, entity or projection in ``part_of`` does not.
    """
    part_of_cls = model_cls.meta_.part_of
    entity_field_names = set(declared_fields(part_of_cls).keys())

    _SKIP = {"Meta", "meta_", "element_type"}
    _DESCRIPTOR_TYPES = (classmethod, staticmethod, property)
    model_field_names = {
        name
        for name, value in vars(model_cls).items()
        if not name.startswith("_")
        and name not in _SKIP
        and not callable(value)
        and not isinstance(value, _DESCRIPTOR_TYPES)
    }

    extra = model_field_names - entity_field_names
    if extra:
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` has field(s) "
            f"{extra} not declared in `{part_of_cls.__name__}`"
        )


def database_model_factory[T](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build a database model class from ``element_cls`` and the decorator options."""
    element_cls = _derive_element_class(element_cls, BaseDatabaseModel, **opts)

    # The derived class is always a ``BaseDatabaseModel`` subclass at runtime.
    # The cast lets mypy and pyright see ``meta_``.
    model_cls = cast("type[BaseDatabaseModel]", element_cls)

    if not model_cls.meta_.part_of:
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` should be associated with an "
            "Aggregate, an Entity or a Projection"
        )

    _check_part_of_kind(model_cls)
    validate_model_indexes(model_cls)

    # A string target is resolved at ``domain.init()``, which runs this
    # check once the target class is known.
    if not isinstance(model_cls.meta_.part_of, str):
        check_target_takes_database_model(model_cls, location="Domain.database_model")
        check_database_model_fields(model_cls)

    return element_cls
