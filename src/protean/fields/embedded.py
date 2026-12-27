"""Fields that embed a value object in an entity."""

from collections.abc import Mapping
from types import GenericAlias, UnionType
from typing import TYPE_CHECKING, Annotated, Any, Union, get_args, get_origin, override

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, PydanticKnownError, core_schema

from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Field
from protean.fields.base import _FieldValidatorError, dict_refusal_message
from protean.utils import DomainObjects
from protean.utils.reflection import declared_fields

if TYPE_CHECKING:
    from protean.core.value_object import BaseValueObject


class _ShadowField(Field):
    """Describe one stored column of an embedded value object.

    ``attributes()`` returns one per field of the value object. The element
    holds the value object itself and never an attribute under the column name.
    """

    def __init__(
        self,
        owner: Any,
        field_name: str,
        field_obj: Field,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)

        self.owner = owner
        self.field_name = field_name
        self.field_obj = field_obj

    @property
    def stored_required(self) -> bool:
        """Whether the stored value must be present.

        True only when the owning value object field and the inner field are
        both required, because an unset optional value object leaves every
        column empty. ``required`` stays the inner field's flag.
        """
        return bool(self.owner.required and self.field_obj.required)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` without validation: the value object validates it."""
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Raise ``NotImplementedError``: the value object serializes its own fields."""
        raise NotImplementedError


def _build_columns(
    owner: Any, value_object_cls: "type[BaseValueObject]", field_name: str | None
) -> dict[str, _ShadowField]:
    """Return a ``_ShadowField`` per field of ``value_object_cls``, keyed by its name.

    A column is named ``<field_name>_<inner name>``, or the inner field's
    ``referenced_as``. A value object with no ``field_name``, such as a list
    item type, names each column by the inner name.
    """
    columns: dict[str, _ShadowField] = {}
    for inner_name, inner_obj in declared_fields(value_object_cls).items():
        column = _ShadowField(
            owner, inner_name, inner_obj, referenced_as=inner_obj.referenced_as
        )
        if inner_obj.referenced_as:
            column.attribute_name = inner_obj.referenced_as
        elif field_name is not None:
            column.attribute_name = f"{field_name}_{inner_name}"
        else:
            column.attribute_name = inner_name
        columns[inner_name] = column
    return columns


class ValueObject(Field):
    """A field that embeds a value object in an entity.

    The entity holds the value object itself. The database stores each field of
    the value object in its own column, named ``<field>_<value object field>``
    unless the value object field sets ``referenced_as``.

    Args:
        value_object_cls: The value object class, or its name as a string for the
            domain to resolve later.
        *args: Options passed on to ``Field``.
        **kwargs: Options passed on to ``Field``.

    Raises:
        IncorrectUsageError: ``value_object_cls`` is not a value object class.
    """

    def __init__(
        self,
        value_object_cls: "str | type",
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)

        self._value_object_cls: type[BaseValueObject] | str = (
            value_object_cls
            if isinstance(value_object_cls, str)
            else self._validate_value_object_cls(value_object_cls)
        )

        self._embedded_fields: dict[str, _ShadowField] = {}

    def _validate_value_object_cls(
        self, value_object_cls: type
    ) -> "type[BaseValueObject]":
        from protean.core.value_object import BaseValueObject  # noqa: PLC0415

        if not issubclass(value_object_cls, BaseValueObject):
            raise IncorrectUsageError(
                f"`{value_object_cls.__name__}` is not a valid Value Object "
                "and cannot be embedded in a Value Object field"
            )
        return value_object_cls

    @property
    def value_object_cls(self) -> "type[BaseValueObject] | str":
        """Return the value object class, or its name until the domain resolves it."""
        return self._value_object_cls

    def _resolve_to_cls(
        self,
        domain: Any,
        value_object_cls: "type[BaseValueObject]",
        owner_cls: Any,
    ) -> None:
        assert isinstance(self._value_object_cls, str)
        self._validate_value_object_cls(value_object_cls)

        self._value_object_cls = value_object_cls

        self._construct_embedded_fields()

        # Refresh the attribute name now that the class is resolved.
        self.attribute_name = self.get_attribute_name()

    @property
    def embedded_fields(self) -> dict[str, _ShadowField]:
        """Return the shadow fields, keyed by value object field name."""
        if len(self._embedded_fields) == 0:
            self._construct_embedded_fields()

        return self._embedded_fields

    def _construct_embedded_fields(self) -> None:
        # ``_resolve_to_cls`` has replaced a forward-reference string by now.
        assert not isinstance(self._value_object_cls, str)
        # A domain that registers the class after another one closed can
        # resolve the name to a value object with other fields.
        self._embedded_fields.clear()
        self._embedded_fields.update(
            _build_columns(self, self._value_object_cls, self.field_name)
        )

    @override
    def __set_name__(self, entity_cls: type, name: str) -> None:
        super().__set_name__(entity_cls, name)

    def get_shadow_fields(self) -> list[tuple[str | None, _ShadowField]]:
        """Return ``(column name, shadow field)`` pairs, one per stored column."""
        return [
            (field.attribute_name, field) for field in self.embedded_fields.values()
        ]

    @override
    def _cast_to_type(self, value: Any) -> Any:
        # ``_resolve_to_cls`` has replaced a forward-reference string by now.
        assert not isinstance(self._value_object_cls, str)

        if isinstance(value, dict):
            message = dict_refusal_message(self._value_object_cls, value)
            raise ValidationError({self.field_name or "_entity": [message]})

        if not isinstance(value, self._value_object_cls):
            self.fail("invalid", value=value)
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        return (
            {
                field_name: shadow_field_obj.field_obj.as_dict(
                    getattr(value, field_name, None)
                )
                for field_name, shadow_field_obj in self.embedded_fields.items()
            }
            # ``__bool__`` makes a value object of all defaults, such as all zeros,
            # falsy. It is still set, so it serializes to its dict.
            if value is not None
            else None
        )

    def _load_assigned(self, value: Any) -> Any:
        """Return ``value`` after the checks, or ``None`` as is inside ``rebuilding()``.

        Raises:
            ValidationError: ``value`` fails one of the checks, or the field is
                unique and ``value`` holds NaN or infinity.
        """
        from protean.fields.spec import is_rebuilding  # noqa: PLC0415
        from protean.fields.unique_value import refuse_non_finite  # noqa: PLC0415

        # A stored record whose columns are all empty loads the field as
        # ``None``, even when it is required.
        if value is None and is_rebuilding():
            return None
        loaded = self._load(value)
        if self.unique and loaded is not None:
            assert self.field_name is not None
            refuse_non_finite(self.field_name, loaded)
        return loaded

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        value = self._load_assigned(value)

        # ``if value`` would reset a falsy value object of all defaults, as in
        # ``as_dict``.
        if value is not None:
            instance.__dict__[self.field_name] = value
        else:
            self._reset_values(instance)

        if hasattr(instance, "state_"):
            instance.state_.mark_changed()

    @override
    def __delete__(self, instance: Any) -> None:
        self._reset_values(instance)

    def _reset_values(self, instance: Any) -> None:
        instance.__dict__.pop(self.field_name, None)


def embedded_value_object_cls(field_obj: Any) -> "type[BaseValueObject] | None":
    """Return the value object class ``field_obj`` embeds, or ``None``.

    A ``ValueObject`` field embeds one, and so does a field annotated with one
    value object class, alone or with ``| None``. A ``ValueObject`` field whose
    class is still a name, and a framework field stored in one column, return
    ``None``.
    """
    from protean.core.value_object import BaseValueObject  # noqa: PLC0415
    from protean.fields.resolved import ResolvedField, _sole_member  # noqa: PLC0415

    if isinstance(field_obj, ValueObject):
        value_object_cls = field_obj.value_object_cls
        return None if isinstance(value_object_cls, str) else value_object_cls
    if isinstance(field_obj, ResolvedField) and not field_obj._stored_whole:
        python_type = _sole_member(field_obj._python_type)
        if isinstance(python_type, type) and issubclass(python_type, BaseValueObject):
            return python_type
    return None


def stored_columns(field_obj: Any) -> dict[str, _ShadowField]:
    """Return the stored columns of an embedded value object field.

    The columns are keyed by the value object's field name. A field that embeds
    no value object returns an empty dict.
    """
    if isinstance(field_obj, ValueObject):
        if isinstance(field_obj.value_object_cls, str):
            return {}
        return field_obj.embedded_fields
    value_object_cls = embedded_value_object_cls(field_obj)
    if value_object_cls is None:
        return {}
    # The columns are kept on the field with the class they were built from. A
    # rebuild after ``domain.init()`` resolves a quoted name can change the class.
    cached = getattr(field_obj, "_value_object_columns", None)
    if cached is None or cached[0] is not value_object_cls:
        cached = (
            value_object_cls,
            _build_columns(field_obj, value_object_cls, field_obj.field_name),
        )
        field_obj._value_object_columns = cached
    return cached[1]


def is_flattened_name(field_obj: Any, name: str) -> bool:
    """Return whether ``name`` is a flattened name of an embedded value object field.

    The flattened names are the field's stored column names. A column that
    holds a nested value object adds ``<column>_<nested field>`` for each field
    of the nested value object, at every depth.
    """
    return any(
        _names_column(column.attribute_name, column.field_obj, name)
        for column in stored_columns(field_obj).values()
        if column.attribute_name is not None
    )


def _names_column(prefix: str, field_obj: Any, name: str) -> bool:
    # The walk follows only the prefixes of ``name``, so it ends on a value
    # object that embeds itself.
    if name == prefix:
        return True
    if not name.startswith(f"{prefix}_"):
        return False
    nested_cls = embedded_value_object_cls(field_obj)
    if nested_cls is None:
        return False
    return any(
        _names_column(f"{prefix}_{inner_name}", inner_obj, name)
        for inner_name, inner_obj in declared_fields(nested_cls).items()
    )


class ValueObjectFromEntity(ValueObject):
    """A value object field whose class is derived from an entity class.

    ``value_object_from_entity()`` builds the value object class when the class body
    runs. The caller writes no value object class::

        class PlaceOrder(BaseCommand):
            items: List(content_type=ValueObjectFromEntity(OrderItem))

    Args:
        entity_cls: The entity class to derive the value object class from.
        **kwargs: Options passed on to ``ValueObject``.

    Raises:
        IncorrectUsageError: A projected ``HasOne``, ``HasMany`` or
            ``ValueObject`` field of ``entity_cls`` still names its target as a
            string. Pass the target class itself.
    """

    def __init__(self, entity_cls: type, **kwargs: Any) -> None:
        from protean.core.value_object import value_object_from_entity  # noqa: PLC0415

        vo_cls = value_object_from_entity(entity_cls)
        super().__init__(value_object_cls=vo_cls, **kwargs)


class _RefusesDict:
    """Pydantic metadata that refuses a dict where the field takes a value object.

    It sits on the annotation of the whole field, such as ``list[Address]``. It
    refuses any other mapping too. An annotation that names no value object
    keeps its own schema.
    """

    def __get_pydantic_core_schema__(
        self, source_type: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        # Pydantic passes the annotation after it resolves a quoted name.
        if not _is_value_object(source_type):
            return handler(_refuse_dicts_inside(source_type))

        def refuse(value: Any) -> Any:
            if isinstance(value, Mapping):
                raise _FieldValidatorError(
                    [dict_refusal_message(source_type, value)], []
                )
            if not isinstance(value, source_type):
                # Pydantic's own message offers a dictionary.
                raise PydanticKnownError(
                    "is_instance_of", {"class": source_type.__name__}
                )
            return value

        return core_schema.no_info_before_validator_function(
            refuse, handler(source_type)
        )


class _DescriptorRefusesDict(_RefusesDict):
    """The ``_RefusesDict`` of a field that a ``ValueObject(...)`` descriptor declares."""


def _is_value_object(annotation: Any) -> bool:
    return (
        isinstance(annotation, type)
        and getattr(annotation, "element_type", None) == DomainObjects.VALUE_OBJECT
    )


def _refuse_dicts_inside(annotation: Any) -> Any:
    """Return ``annotation`` with ``_RefusesDict`` on each value object in its union or collection."""
    if _is_value_object(annotation):
        return Annotated[annotation, _RefusesDict()]
    origin = get_origin(annotation)
    if origin not in (Union, UnionType, list, set, dict):
        return annotation
    args = get_args(annotation)
    checked = tuple(_refuse_dicts_inside(arg) for arg in args)
    if checked == args:
        return annotation
    if origin in (Union, UnionType):
        return Union[checked]  # noqa: UP007 - the members are a tuple built at run time
    return GenericAlias(origin, checked)


def holds_value_object(annotation: Any) -> bool:
    """Return whether ``annotation`` is a value object class, or a union or collection of one."""
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return _is_value_object(annotation) or (
        _refuse_dicts_inside(annotation) is not annotation
    )


def refuse_dicts(annotation: Any) -> Any:
    """Return ``annotation`` with a check that refuses a dict in place of a value object."""
    metadata = getattr(annotation, "__metadata__", ())
    if any(isinstance(item, _RefusesDict) for item in metadata):
        return annotation
    return Annotated[annotation, _RefusesDict()]
