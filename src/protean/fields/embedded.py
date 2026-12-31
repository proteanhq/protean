"""Fields that embed a value object in an entity."""

from collections.abc import Mapping
from types import GenericAlias, UnionType
from typing import TYPE_CHECKING, Annotated, Any, Union, get_args, get_origin, override

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, PydanticKnownError, core_schema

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

        True only when the inner field is required and the owning value object
        field is required and refuses ``None``, because an owner that holds
        ``None`` leaves every column empty. ``required`` stays the inner
        field's flag.
        """
        from protean.fields.resolved import ResolvedField, accepts_none  # noqa: PLC0415

        if isinstance(self.owner, ResolvedField) and accepts_none(self.owner):
            return False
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
    owner: Any, value_object_cls: "type[BaseValueObject]", field_name: str
) -> dict[str, _ShadowField]:
    """Return a ``_ShadowField`` per field of ``value_object_cls``, keyed by its name.

    A column is named ``<field_name>_<inner name>``.
    """
    columns: dict[str, _ShadowField] = {}
    for inner_name, inner_obj in declared_fields(value_object_cls).items():
        column = _ShadowField(owner, inner_name, inner_obj)
        column.computed = owner.computed or inner_obj.computed
        column.attribute_name = f"{field_name}_{inner_name}"
        columns[inner_name] = column
    return columns


def embedded_value_object_cls(field_obj: Any) -> "type[BaseValueObject] | None":
    """Return the value object class ``field_obj`` embeds, or ``None``.

    A field annotated with one value object class, alone or with ``| None``,
    embeds it. A framework field stored in one column returns ``None``.
    """
    from protean.core.value_object import BaseValueObject  # noqa: PLC0415
    from protean.fields.resolved import ResolvedField, _sole_member  # noqa: PLC0415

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
