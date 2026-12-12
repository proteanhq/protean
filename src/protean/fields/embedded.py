"""Fields that embed a value object in an entity."""

from types import NoneType
from typing import TYPE_CHECKING, Any, get_args

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema
from typing_extensions import override

from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Field
from protean.fields.base import _FieldValidatorError, flatten_field_messages
from protean.utils.reflection import declared_fields

if TYPE_CHECKING:
    from protean.core.value_object import BaseValueObject


class _ShadowField(Field):
    """Hold one field of an embedded value object as an attribute of the entity."""

    # ``ValueObject._set_embedded_values`` assigns ``value``. The declaration lets
    # type checkers see it.
    value: Any

    def __init__(
        self,
        owner: "ValueObject",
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
        shadow field empty. ``required`` stays the inner field's flag, which
        validation reads.
        """
        return bool(self.owner.required and self.field_obj.required)

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        """Ignore the assignment: setting the value object fills its shadow fields."""

    @override
    def __delete__(self, instance: Any) -> None:
        self._reset_values(instance)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` without validation.

        ``ValueObject._set_embedded_values`` writes shadow values straight to
        ``instance.__dict__``, and the value object's own fields validate them.
        """
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Raise ``NotImplementedError``: the value object serializes its own fields."""
        raise NotImplementedError

    def _reset_values(self, instance: Any) -> None:
        instance.__dict__.pop(self.field_name, None)


class ValueObject(Field):
    """A field that embeds a value object in an entity.

    Each field of the value object gets a shadow attribute on the entity, named
    ``<field>_<value object field>`` unless the value object field sets
    ``referenced_as``.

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
        for (
            field_name,
            field_obj,
        ) in declared_fields(self._value_object_cls).items():
            self._embedded_fields[field_name] = _ShadowField(
                self,
                field_name,
                field_obj,
                referenced_as=field_obj.referenced_as,
            )

        for embedded_field in self.embedded_fields.values():
            if embedded_field.referenced_as:
                embedded_field.attribute_name = embedded_field.referenced_as
            else:
                # A value object on an entity has a field name, and a standalone
                # one has none.
                if self.field_name is not None:
                    # ``_ShadowField.__init__`` always sets ``field_name``.
                    assert embedded_field.field_name is not None
                    embedded_field.attribute_name = (
                        self.field_name + "_" + embedded_field.field_name
                    )
                else:
                    embedded_field.attribute_name = embedded_field.field_name

    @override
    def __set_name__(self, entity_cls: type, name: str) -> None:
        super().__set_name__(entity_cls, name)

    def get_shadow_fields(self) -> list[tuple[str | None, _ShadowField]]:
        """Return ``(attribute name, shadow field)`` pairs.

        Entity initialization registers each shadow field from them.
        """
        return [
            (field.attribute_name, field) for field in self.embedded_fields.values()
        ]

    @override
    def _cast_to_type(self, value: Any) -> Any:
        # ``_resolve_to_cls`` has replaced a forward-reference string by now.
        assert not isinstance(self._value_object_cls, str)

        if isinstance(value, dict):
            try:
                value = self._value_object_cls(**value)
            except ValidationError as err:
                # A ``ValueObjectList`` item type is never bound to a field name.
                if self.field_name is None:
                    raise
                raise ValidationError(
                    flatten_field_messages(self.field_name, err.messages),
                    codes=err.codes,
                    location=err.location,
                ) from err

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

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        value = self._load(value)

        # ``if value`` would reset a falsy value object of all defaults, as in
        # ``as_dict``.
        if value is not None:
            self._set_own_value(instance, value)
            self._set_embedded_values(instance, value)
        else:
            self._reset_values(instance)

        if hasattr(instance, "state_"):
            instance.state_.mark_changed()

    def _set_own_value(self, instance: Any, value: Any) -> None:
        if value is None:
            instance.__dict__.pop(self.field_name, None)
        else:
            instance.__dict__[self.field_name] = value

    def _set_embedded_values(self, instance: Any, value: Any) -> None:
        if value is None:
            for field_name in self.embedded_fields:
                attribute_name = self.embedded_fields[field_name].attribute_name
                instance.__dict__.pop(attribute_name, None)
                self.embedded_fields[field_name].value = None
        else:
            for field_name in declared_fields(value):
                self.embedded_fields[field_name].value = getattr(value, field_name)
                attribute_name = self.embedded_fields[field_name].attribute_name
                instance.__dict__[attribute_name] = getattr(value, field_name)

    @override
    def __delete__(self, instance: Any) -> None:
        self._reset_values(instance)

    def _reset_values(self, instance: Any) -> None:
        self._set_own_value(instance, None)
        self._set_embedded_values(instance, None)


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


class _ValueObjectFromDict:
    """Pydantic metadata that builds a field's value object from a dict.

    The validator re-raises the value object's ``ValidationError`` as a
    ``_FieldValidatorError``, so the converter keys each message under the
    field's name with a dot: ``{"address": [...]}`` on ``email`` becomes
    ``{"email.address": [...]}``. A value that is not a dict passes through
    unchanged for Pydantic's own type check.
    """

    def __get_pydantic_core_schema__(
        self, source_type: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        # Pydantic passes the annotation after it resolves a string target, so
        # a field declared as ``ValueObject("Email")`` builds ``Email`` here.
        value_object_cls = next(
            arg
            for arg in get_args(source_type) or (source_type,)
            if arg is not NoneType
        )

        def build(value: Any) -> Any:
            if not isinstance(value, dict):
                return value
            try:
                return value_object_cls(**value)
            except ValidationError as err:
                raise _FieldValidatorError(
                    err.messages, err.codes, location=err.location
                ) from err

        return core_schema.no_info_before_validator_function(
            build, handler(source_type)
        )
