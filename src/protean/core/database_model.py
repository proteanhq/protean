"""The database model base class and the factory that registers a database model."""

from abc import abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, get_args, override

from protean.core.index import validate_model_indexes
from protean.core.queryset import Record
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields.association import Association, Reference, _ReferenceField
from protean.fields.embedded import ValueObject, stored_columns
from protean.fields.resolved import identity_value, serialize_custom_value
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
)
from protean.utils.class_form import (
    FRAMEWORK_BUILT,
    RENAME_STRINGS,
    STORED_NAME_RENAMES,
)
from protean.utils.container import Element, OptionsMixin
from protean.utils.from_dict import build_from_dict
from protean.utils.reflection import (
    _field_value,
    attributes,
    declared_fields,
    id_field,
    reference_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.index import RawIndex
    from protean.core.projection import BaseProjection
    from protean.domain import Domain
    from protean.infra.name_translation import QueryNames


class BaseDatabaseModel(Element, OptionsMixin):
    """Base class for database models.

    A database model maps an aggregate, entity or projection to the schema of
    one kind of database. Protean generates a default database model for every
    aggregate. Declare one with ``@domain.database_model`` only to change the
    mapping, for example the table name or adapter-specific field types.

    A subclass must implement ``from_entity()``. The default ``to_entity()``
    reads each attribute under its stored name, as ``stored_names()`` gives it.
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
    def stored_names(cls) -> dict[str, str]:
        """Return the stored name of each attribute the model stores, keyed by domain name.

        A field is keyed by its name, and a value object's attribute by
        ``<field>__<attribute>``. A ``Reference`` that holds one link keys it by
        ``<field>_<linked attribute>``, such as ``order_id``, even when
        ``referenced_as``, or ``via`` on the parent's field, names it
        otherwise. The link of a parent's annotated field with no ``via`` is
        keyed ``<parent>_id``, whatever the parent's identifier is called. A
        ``Reference`` that holds more than one link keys each by the link's own
        name. A ``via`` link that the child declares as a field is keyed by
        that field's name. ``_version`` has no entry.
        Each value is the rename the model declares in its adapter's form,
        else the field's ``referenced_as``, else the attribute name. The
        method opens no connection.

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

    @classmethod
    def _declared_renames(cls, model_cls: type["BaseDatabaseModel"]) -> dict[str, str]:
        """Return the stored name of each attribute ``model_cls`` renames, keyed by the declared name.

        An adapter's model class overrides it to read its own rename form.
        The base reads no form and returns an empty dict.
        """
        return {}

    @classmethod
    def _check_declarations(cls, model_cls: type["BaseDatabaseModel"]) -> None:
        """Refuse a declaration on ``model_cls`` that the adapter cannot store.

        An adapter's model class overrides it. The base refuses nothing.
        """

    @classmethod
    def _version_stored_name(cls) -> str:
        """Return the name the adapter stores ``_version`` under."""
        return "_version"

    @classmethod
    def _get_value(cls, item: Any, key: str) -> Any:
        """Read the value stored under ``key``, a stored name, from a storage record.

        ``to_entity()``, ``to_records()`` and the unique-key check in
        ``DAO.save_if_absent()`` read each value through it. The default reads
        the attribute ``key`` of ``item``. An adapter whose records hold their
        values another way overrides it.
        """
        return getattr(item, key)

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


def _entity_to_dict(
    model_cls: type["BaseDatabaseModel"], entity: Any
) -> dict[str, Any]:
    """Return the entity's attribute values keyed by stored name.

    ``_version`` is keyed by the name the adapter stores it under. An embedded
    value object adds one key per attribute. Every adapter's ``from_entity()``
    uses it.

    Raises:
        IncorrectUsageError: When a value object is a subclass of its field's
            declared class and adds fields that have no column.
    """
    names = _query_names(model_cls)
    item_dict: dict[str, Any] = {}
    for name in names.names.values():
        if name.is_path:
            continue
        # A ``Custom`` field holds an instance of an application-defined type,
        # and an Enum or ``uuid.UUID`` field holds a member or a ``UUID``. A
        # SQL driver rejects a custom instance or an Enum member on write.
        # Every adapter's ``from_entity`` calls this function. Converting the
        # value here hands every adapter the same plain value. ``to_entity``
        # hands that value back to the field's parser. An identifier keeps the
        # object the entity holds.
        item_dict[name.stored] = serialize_custom_value(
            name.field, _field_value(entity, name.python_name)
        )
    for field_name, field_obj in value_object_fields(model_cls.meta_.part_of).items():
        columns = value_object_to_columns(field_obj, _field_value(entity, field_name))
        item_dict.update(names.stored_values(columns))
    return item_dict


def _query_names(model_cls: type["BaseDatabaseModel"]) -> "QueryNames":
    # ``name_translation`` reads the stored names this module defines.
    from protean.infra.name_translation import query_names  # noqa: PLC0415

    return query_names(model_cls)


def value_object_to_columns(field_obj: Any, value: Any) -> dict[str, Any]:
    """Return the stored column values of ``value``, keyed by path, such as ``ship__city``.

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
        inner_value = None if value is None else _field_value(value, inner_name)
        columns[f"{field_obj.field_name}__{inner_name}"] = serialize_custom_value(
            column, inner_value
        )
    return columns


def value_object_from_columns(
    field_obj: Any, read: Callable[[str], Any]
) -> dict[str, Any] | None:
    """Return the value object's field values read from its stored columns.

    ``read`` returns the stored value of one path, such as ``ship__city``. The
    result is keyed by the value object's field names, and holds every column as stored,
    ``None`` included, so a stored ``None`` does not take the field's default.
    It leaves out the column of a ``@computed`` field. It is ``None`` when
    :func:`loads_empty_as_none` holds for the field and every other column is
    ``None``. When the value object has only ``@computed`` fields, their columns
    decide.
    """
    columns = stored_columns(field_obj)
    values = {
        inner_name: read(f"{field_obj.field_name}__{inner_name}")
        for inner_name, column in columns.items()
        if not column.computed
    }
    if loads_empty_as_none(field_obj):
        deciding = values or {
            inner_name: read(f"{field_obj.field_name}__{inner_name}")
            for inner_name in columns
        }
        if all(value is None for value in deciding.values()):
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


def declared_attribute_names(model_cls: type[BaseDatabaseModel]) -> set[str]:
    """Return the names of the attributes a database model declares in its class body.

    Methods, descriptors and names that start with ``_`` are left out.
    """
    _SKIP = {"Meta", "meta_", "element_type"}
    _DESCRIPTOR_TYPES = (classmethod, staticmethod, property)
    return {
        name
        for name, value in vars(model_cls).items()
        if not name.startswith("_")
        and name not in _SKIP
        and not callable(value)
        and not isinstance(value, _DESCRIPTOR_TYPES)
    }


def _undeclared_names(model_cls: type[BaseDatabaseModel]) -> set[str]:
    """Return the names ``model_cls`` declares that its target does not have."""
    part_of = model_cls.meta_.part_of
    return (
        declared_attribute_names(model_cls)
        - set(declared_fields(part_of))
        - set(attributes(part_of))
    )


def _may_name_a_later_link(model_cls: type[BaseDatabaseModel]) -> bool:
    """Return whether ``model_cls`` declares a name that ``domain.init()`` can still add to its target.

    ``domain.init()`` adds the links of a parent's fields to child entities only.
    """
    return model_cls.meta_.part_of.element_type == DomainObjects.ENTITY and bool(
        _undeclared_names(model_cls)
    )


def check_database_model_fields(model_cls: type[BaseDatabaseModel]) -> None:
    """Check that every attribute a database model declares exists on its target.

    A model may declare a field name of its target or a name ``attributes()``
    returns, such as a value object's derived attribute or a link attribute.
    ``meta_.part_of`` must already be a class.

    Raises:
        IncorrectUsageError: When the model declares a name that is neither.
    """
    extra = _undeclared_names(model_cls)
    if extra:
        raise _undeclared_names_error(model_cls, extra)


def _undeclared_names_error(
    model_cls: type[BaseDatabaseModel], names: set[str]
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Database Model `{model_cls.__name__}` has field(s) "
        f"{names} not declared in `{model_cls.meta_.part_of.__name__}`"
    )


def _refuse_replaced_link_names(model_cls: type[BaseDatabaseModel]) -> None:
    """Refuse ``<parent>_<identifier>`` on a registered model whose target's link is ``<parent>_id``.

    The target has an attribute of that name until ``domain.init()`` adds the
    link of an annotated field, so a model that registers earlier can declare it.

    Raises:
        IncorrectUsageError: The model declares the name as a rename or a
            column, and the target has no field or attribute of that name.
    """
    part_of = model_cls.meta_.part_of
    # Registration removed the rename strings from the class.
    declared = declared_attribute_names(model_cls) | set(
        vars(model_cls).get(RENAME_STRINGS, {})
    )
    refused = declared & _replaced_link_names(part_of).keys() - set(
        declared_fields(part_of)
    ) - set(attributes(part_of))
    if refused:
        raise _undeclared_names_error(model_cls, refused)


@dataclass(frozen=True)
class _StoredName:
    """The names of one stored attribute before a database model renames it."""

    attribute: str
    """The name ``attributes()`` returns, which is the stored name."""

    default: str
    """The stored name with no ``referenced_as``."""

    field: str
    """The name of the field of ``part_of`` that holds the attribute."""

    generated_link: bool = False
    """Whether Protean added both the attribute and the ``Reference`` that holds it."""


def unresolved_value_objects(part_of: Any) -> dict[str, str]:
    """Return the value object name of each ``ValueObject`` field of ``part_of`` that holds a name.

    ``domain.init()`` resolves each name to its class.
    """
    return {
        field_name: field_obj.value_object_cls
        for field_name, field_obj in declared_fields(part_of).items()
        if isinstance(field_obj, ValueObject)
        and isinstance(field_obj.value_object_cls, str)
    }


def _stored_name_entries(part_of: Any) -> dict[str, _StoredName]:
    """Return the names of each attribute ``part_of`` stores, keyed by domain name.

    ``_version`` has no entry.
    """
    return dict(stored_name_pairs(part_of))


def stored_name_pairs(part_of: Any) -> list[tuple[str, _StoredName]]:
    """Return the domain name and the stored names of each attribute ``part_of`` stores.

    ``domain.init()`` refuses an element that gives two attributes one domain
    name. ``_version`` has no pair.
    """
    columns = {
        column.attribute_name: (
            f"{field_name}__{inner}",
            f"{field_name}_{inner}",
            field_name,
        )
        for field_name, field_obj in value_object_fields(part_of).items()
        for inner, column in stored_columns(field_obj).items()
        if column.attribute_name is not None
    }
    pairs: list[tuple[str, _StoredName]] = []
    for attr_name, attr_obj in attributes(part_of).items():
        if attr_name == "_version":
            continue
        field = attr_obj.field_name or attr_name
        generated_link = False
        if attr_name in columns:
            key, default, field = columns[attr_name]
        elif isinstance(attr_obj, _ReferenceField):
            reference = attr_obj.reference
            field = reference.field_name or attr_name
            generated_link = reference._auto_generated
            # With two links, the order of the parent's fields decides which
            # one is the reference's own, so each goes by its own name. The link
            # of an annotated field with no ``via`` is ``<parent>_id`` for any
            # identifier, so it does too.
            if reference.extra_links or reference._annotation_link:
                key = default = attr_name
            else:
                key = default = f"{field}_{reference.linked_attribute}"
        elif attr_obj.referenced_as:
            key = default = field
        else:
            key = default = attr_name
        names = _StoredName(
            attribute=attr_name,
            default=default,
            field=field,
            generated_link=generated_link,
        )
        pairs.append((key, names))
    return pairs


def renamed_stored_names(model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
    """Return each entry of ``stored_names()`` that the IR cannot derive from the element's fields.

    That is each stored name other than the default, which is the name with no
    ``referenced_as`` and no rename. It is also the link of an annotated field
    with no ``via`` when the parent's identifier is not named ``id``, and the
    ``<parent>_<identifier>`` link beside it, unless the child declares that link
    as a field. The keys are sorted.
    """
    part_of = model_cls.meta_.part_of
    entries = _stored_name_entries(part_of)
    replaced = _replaced_link_names(part_of)
    # Without the second link, the IR of a child with two links would match that
    # of a child with one.
    links = set(replaced.values()) | (replaced.keys() - set(declared_fields(part_of)))
    return {
        key: stored
        for key, stored in sorted(model_cls.stored_names().items())
        if stored != entries[key].default or key in links
    }


def _replaced_link_names(part_of: Any) -> dict[str, str]:
    """Return the link of each annotated field with no ``via``, keyed by ``<parent>_<identifier>``.

    A link that has that name already is left out.
    """
    links: dict[str, str] = {}
    for name, field_obj in reference_fields(part_of).items():
        reference = cast(Any, field_obj)
        link = reference._annotation_link
        derived = f"{name}_{reference.linked_attribute}"
        if link is not None and link != derived:
            links[derived] = link
    return links


def string_renames(model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
    """Return each ``str`` attribute ``model_cls`` declares, keyed by its name.

    The memory and Elasticsearch models read a declared string as the stored
    name of the attribute it is assigned to.
    """
    return {
        name: value
        for name in declared_attribute_names(model_cls)
        if isinstance(value := vars(model_cls)[name], str)
    }


def _refuse_inherited_renames(model_cls: type[BaseDatabaseModel]) -> None:
    """Refuse a rename string that ``model_cls`` inherits from a database model.

    A string that ``model_cls``, or a class between the two, declares again is
    not inherited. A base that is already registered counts with the strings
    that registration removed from it.

    Raises:
        IncorrectUsageError: A database model that ``model_cls`` subclasses
            declares a rename string that no nearer class declares again, or
            ``model_cls`` stores an attribute under the name of such a string.
    """
    stored = {value: name for name, value in string_renames(model_cls).items()}
    declared = set(vars(model_cls))
    for base in model_cls.__mro__[1:]:
        if (
            not issubclass(base, BaseDatabaseModel)
            or base is BaseDatabaseModel
            or vars(base).get(FRAMEWORK_BUILT)
        ):
            continue
        strings = {**vars(base).get(RENAME_STRINGS, {}), **string_renames(base)}
        inherited = sorted(strings.keys() - declared)
        if inherited:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` inherits the rename "
                f"`{inherited[0]}` from `{base.__name__}`. Declare the rename "
                f"on `{model_cls.__name__}`, the class the domain registers."
            )
        # An elasticsearch-dsl document drops a loaded value whose field name
        # is a class attribute, and the base's string is one.
        masked = sorted(strings.keys() & stored.keys())
        if masked:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` stores "
                f"`{stored[masked[0]]}` under `{masked[0]}`, and "
                f"`{base.__name__}` declares the rename string `{masked[0]}`, "
                f"which would hide the stored value. Remove `{masked[0]}` from "
                f"`{base.__name__}`."
            )
        declared |= vars(base).keys() | strings.keys()


def _renames_by_key(
    model_cls: type[BaseDatabaseModel], declared: Mapping[str, str]
) -> dict[str, str]:
    """Return ``declared``, a map keyed by declared attribute name, keyed by domain name.

    A model declares a rename under the default name of an attribute or the
    name ``attributes()`` returns.

    Raises:
        IncorrectUsageError: A declared name matches neither, such as the name
            of a ``HasMany``, ``ValueObject`` or ``Reference`` field, or a
            stored name is empty or starts with ``-``.
    """
    entries = _stored_name_entries(model_cls.meta_.part_of)
    aliases: dict[str, str] = {}
    for key, entry in entries.items():
        aliases[entry.default] = key
        aliases[entry.attribute] = key
    unknown = sorted(set(declared) - aliases.keys())
    if unknown:
        name = unknown[0]
        stored = sorted(
            f"`{entry.attribute}`" for entry in entries.values() if entry.field == name
        )
        hint = (
            f"Rename the attribute it stores instead: {', '.join(stored)}."
            if stored
            else "Rename an attribute that the model stores."
        )
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` renames `{name}` to "
            f"`{declared[name]}`, and `{name}` has no stored attribute of that "
            f"name. {hint}"
        )
    empty = sorted(name for name, stored in declared.items() if not stored)
    if empty:
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` renames `{empty[0]}` to an "
            f"empty name. Give `{empty[0]}` a stored name of at least one "
            f"character."
        )
    dashed = sorted(name for name, stored in declared.items() if stored[0] == "-")
    if dashed:
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` renames `{dashed[0]}` to "
            f"`{declared[dashed[0]]}`. A leading `-` in a sort key means "
            f"descending order, so give `{dashed[0]}` a stored name that starts "
            f"with another character."
        )
    return {aliases[name]: stored for name, stored in declared.items()}


def _model_renames(model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
    """Return the renames of ``model_cls``, keyed by domain name.

    Registration keeps them on the class. Otherwise the adapter of the
    model's ``database_type`` reads them.

    Raises:
        IncorrectUsageError: ``_refuse_inherited_renames`` or
            ``_renames_by_key`` refuses the model, or a model of an entity
            renames a name that the entity does not have.
        ConfigurationError: The model declares an attribute, and the adapter
            of its ``database_type`` fails to load.
    """
    # A model class an adapter builds declares no rename of its own, and takes
    # those of the model it builds on. Any other class has only its own.
    if vars(model_cls).get(FRAMEWORK_BUILT):
        return cast("dict[str, str]", getattr(model_cls, STORED_NAME_RENAMES, {}))
    registered = vars(model_cls).get(STORED_NAME_RENAMES)
    if registered is not None:
        return cast("dict[str, str]", registered)
    _refuse_inherited_renames(model_cls)
    database_type = getattr(model_cls.meta_, "database_type", None)
    if database_type is None or not declared_attribute_names(model_cls):
        return {}
    adapter_model = _adapter_model_or_error(model_cls, database_type)
    declared = adapter_model._declared_renames(model_cls)
    if _may_name_a_later_link(model_cls):
        waiting = sorted(_undeclared_names(model_cls) & declared.keys())
        if waiting:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` renames `{waiting[0]}`, "
                f"which `{model_cls.meta_.part_of.__name__}` does not have. "
                f"`domain.init()` adds the links of a child entity. Call "
                f"`stored_names()` after `domain.init()`."
            )
    return _renames_by_key(model_cls, declared)


def _adapter_model_or_error(
    model_cls: type[BaseDatabaseModel], database_type: str
) -> type[BaseDatabaseModel]:
    """Return the model class of the adapter for ``database_type``.

    Raises:
        ConfigurationError: The adapter fails to load. The message names
            ``model_cls``, ``database_type`` and the load error.
    """
    from protean.infra.database import _adapter_model_class  # noqa: PLC0415

    try:
        return _adapter_model_class(database_type)
    except ConfigurationError as exc:
        raise ConfigurationError(
            f"Database Model `{model_cls.__name__}` declares attributes for "
            f"database_type `{database_type}`, and that adapter fails to load, "
            f"so its renames cannot be read: {exc}"
        ) from exc


def register_stored_names(model_cls: type[BaseDatabaseModel]) -> None:
    """Read the renames ``model_cls`` declares and keep them on the class.

    A rename string leaves the class, so it never masks a stored value. A
    class that already holds its renames keeps them. When the adapter of
    ``database_type`` fails to load, the class keeps its declarations, and
    only the check for an inherited rename string runs. ``meta_.part_of``
    must already be a class.

    Raises:
        IncorrectUsageError: The model renames an attribute and leaves
            ``database_type`` unset, or declares a form its adapter cannot
            store. Also when ``_refuse_inherited_renames``,
            ``_renames_by_key`` or ``_check_rename_conflicts`` refuses it.
    """
    # A second registration finds no rename string, because the first one
    # removed them, and would replace the map with an empty one.
    if STORED_NAME_RENAMES in vars(model_cls):
        return
    _refuse_inherited_renames(model_cls)
    if not declared_attribute_names(model_cls):
        setattr(model_cls, STORED_NAME_RENAMES, {})
        return

    database_type = model_cls.meta_.database_type
    if database_type is None:
        _refuse_renames_without_database_type(model_cls)
        setattr(model_cls, STORED_NAME_RENAMES, {})
        return

    try:
        adapter_model = _adapter_model_or_error(model_cls, database_type)
    except ConfigurationError:
        return
    adapter_model._check_declarations(model_cls)
    declared = adapter_model._declared_renames(model_cls)
    renames = _renames_by_key(model_cls, declared)
    _check_rename_conflicts(
        model_cls, renames, declared, adapter_model._version_stored_name()
    )
    strings = {
        name: value
        for name, value in string_renames(model_cls).items()
        if name in declared
    }
    for name in strings:
        delattr(model_cls, name)
    setattr(model_cls, RENAME_STRINGS, strings)
    setattr(model_cls, STORED_NAME_RENAMES, renames)


def _recheck_registered_renames(model_cls: type[BaseDatabaseModel]) -> None:
    """Check the renames kept on ``model_cls`` against the attributes its target has now.

    Raises:
        IncorrectUsageError: ``_check_rename_conflicts`` refuses a rename.
    """
    renames = vars(model_cls)[STORED_NAME_RENAMES]
    if not renames:
        return
    adapter_model = _adapter_model_or_error(model_cls, model_cls.meta_.database_type)
    # Registration removed the rename strings from the class, and a renaming
    # column stays on it.
    declared = {
        **vars(model_cls).get(RENAME_STRINGS, {}),
        **adapter_model._declared_renames(model_cls),
    }
    _check_rename_conflicts(
        model_cls, renames, declared, adapter_model._version_stored_name()
    )


def _refuse_renames_without_database_type(model_cls: type[BaseDatabaseModel]) -> None:
    """Refuse a model with no ``database_type`` that any adapter reads as renaming.

    Raises:
        IncorrectUsageError: The model class of a registered adapter reads a
            declared attribute as a rename.
    """
    from protean.infra.database import _adapter_model_classes  # noqa: PLC0415

    for adapter_model in _adapter_model_classes():
        declared = adapter_model._declared_renames(model_cls)
        if declared:
            name, stored = next(iter(sorted(declared.items())))
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` renames `{name}` to "
                f"`{stored}` and leaves `database_type` unset. A rename form "
                f"belongs to one adapter, so set `database_type` to the "
                f"database it serves."
            )


def _refuse_replaced_link_renames(
    model_cls: type[BaseDatabaseModel], renames: Mapping[str, str]
) -> None:
    """Refuse a rename of a link that ``domain.init()`` gave another domain name.

    A ``Reference`` that holds more than one link gives each its own name as
    the domain name.

    Raises:
        IncorrectUsageError: A key of ``renames`` is no domain name any more.
    """
    part_of = model_cls.meta_.part_of
    entries = _stored_name_entries(part_of)
    for key, stored in sorted(renames.items()):
        if key in entries:
            continue
        links = ", ".join(
            f"`{link}`"
            for reference in reference_fields(part_of).values()
            for link, _ in cast(Any, reference).link_fields()
        )
        raise IncorrectUsageError(
            f"Database Model `{model_cls.__name__}` renames `{key}` to "
            f"`{stored}`, and `domain.init()` gave the links of "
            f"`{part_of.__name__}` other names: {links}. Remove the rename, or "
            f"name the link with `via` on the parent's field."
        )


def _refuse_replaced_link_columns(model_cls: type[BaseDatabaseModel]) -> None:
    """Refuse a column declared under the default name of a link that ``via`` names.

    Only a ``via`` on a parent field built from an annotation counts. A rename
    that the model's adapter reads is left to the other checks. The links of the
    target must already be wired.

    Raises:
        IncorrectUsageError: The model declares the default name, and its
            target has no field or link of that name.
    """
    part_of = model_cls.meta_.part_of
    undeclared = _undeclared_names(model_cls)
    if not undeclared:
        return
    undeclared -= _readable_renames(model_cls).keys()
    for name, field_obj in reference_fields(part_of).items():
        reference = cast(Reference, field_obj)
        if not reference._auto_generated or not _has_annotated_via(reference, part_of):
            continue
        # An annotated field links as ``<parent>_id``, and a ``Reference``
        # by itself links as ``<parent>_<identifier>``.
        defaults = {f"{name}_id", f"{name}_{reference.linked_attribute}"}
        replaced = sorted(defaults & undeclared)
        if replaced:
            parent = cast(type, reference.to_cls).__name__
            links = ", ".join(
                sorted(f"`{link}`" for link, _ in reference.link_fields())
            )
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` declares `{replaced[0]}`, "
                f"and `via` on `{parent}` gives `{part_of.__name__}` no link of "
                f"that name. `{part_of.__name__}` links to `{parent}` through: "
                f"{links}. Declare the column under the name of its link."
            )


def _has_annotated_via(reference: Reference, child: type) -> bool:
    """Return whether an annotated field of the target of ``reference`` holds ``child`` and sets ``via``."""
    parent = reference.to_cls
    return not isinstance(parent, str) and any(
        isinstance(field_obj, Association)
        and getattr(field_obj, "_from_annotation", False)
        and field_obj.to_cls is child
        and bool(field_obj.via)
        for field_obj in declared_fields(parent).values()
    )


def _readable_renames(model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
    """Return the renames ``model_cls`` declares.

    Returns no renames when ``database_type`` is unset or its adapter does not load.
    """
    database_type = model_cls.meta_.database_type
    if database_type is None:
        return {}
    try:
        adapter_model = _adapter_model_or_error(model_cls, database_type)
    except ConfigurationError:
        return {}
    return adapter_model._declared_renames(model_cls)


def _check_rename_conflicts(
    model_cls: type[BaseDatabaseModel],
    renames: Mapping[str, str],
    declared: Mapping[str, str],
    version_name: str,
) -> None:
    """Refuse a rename of a field or link that already has another stored name, and a stored name used twice.

    ``renames`` is keyed by domain name, and ``declared`` holds the same renames
    keyed by the name the model declares. ``version_name`` is the name the
    adapter stores ``_version`` under.

    A link that ``via`` names on a ``Reference`` Protean added takes a rename
    under the ``via`` name.

    Raises:
        IncorrectUsageError: ``referenced_as``, or ``via`` on the parent's
            field, already gives a renamed attribute a stored name other than
            its default, or a stored name holds a second attribute or the
            version.
    """
    _refuse_replaced_link_renames(model_cls, renames)
    part_of = model_cls.meta_.part_of
    entries = _stored_name_entries(part_of)
    stores_version = "_version" in attributes(part_of)
    for key, stored in sorted(renames.items()):
        entry = entries[key]
        if stores_version and stored == version_name:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` stores `{key}` under "
                f"`{stored}`, and the adapter stores `_version` under that "
                f"name. Give `{key}` another stored name."
            )
        renames_via_name = entry.generated_link and entry.default not in declared
        if entry.attribute != entry.default and not renames_via_name:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` renames `{key}` to "
                f"`{stored}`, and `{key}` already stores as `{entry.attribute}` "
                f"through `referenced_as` or `via`. Keep one of the two names."
            )
    final = {key: renames.get(key, entry.attribute) for key, entry in entries.items()}
    for key, stored in sorted(renames.items()):
        others = sorted(
            other for other, name in final.items() if name == stored and other != key
        )
        if others:
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` stores `{key}` and "
                f"`{others[0]}` under the same name `{stored}`. Give each "
                f"attribute its own stored name."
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

    # A string target is resolved at ``domain.init()``, which runs these
    # checks once the target class is known.
    if not isinstance(model_cls.meta_.part_of, str):
        check_target_takes_database_model(model_cls, location="Domain.database_model")
        check_fields_and_register_stored_names(
            model_cls, links_wired=model_cls.meta_.part_of in domain._wired_entities
        )

    return element_cls


def check_fields_and_register_stored_names(
    model_cls: type[BaseDatabaseModel], *, links_wired: bool = False
) -> None:
    """Check the attributes ``model_cls`` declares against its target, and read its renames.

    A model whose renames are already read keeps them. They are checked for
    conflicts again, because ``domain.init()`` and ``domain.check()`` add and
    rename the links of a child entity after the model registers. While the
    target names a value object by a string, the value object's attributes are
    unknown, so both steps wait for ``domain.init()`` or ``domain.check()`` to
    call this again. Both steps also wait when a model of an entity declares a
    name the entity does not have, because the name can be a link that those
    two methods add. ``links_wired`` says that the links are added, which ends
    that wait. ``meta_.part_of`` must already be a class.

    Raises:
        IncorrectUsageError: ``check_database_model_fields`` or
            ``register_stored_names`` refuses the model, or the model declares
            ``<parent>_<identifier>``, the target has no attribute of that name,
            and an annotated field names the link ``<parent>_id``. Also, once
            the links are added, when ``_refuse_replaced_link_columns`` refuses it.
    """
    if unresolved_value_objects(model_cls.meta_.part_of):
        return
    if STORED_NAME_RENAMES in vars(model_cls):
        _refuse_replaced_link_names(model_cls)
        _recheck_registered_renames(model_cls)
        if links_wired:
            _refuse_replaced_link_columns(model_cls)
        return
    if links_wired:
        _refuse_replaced_link_columns(model_cls)
    elif _may_name_a_later_link(model_cls):
        return
    check_database_model_fields(model_cls)
    register_stored_names(model_cls)
