"""Module for defining embedded fields"""

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from typing_extensions import override

from protean.exceptions import IncorrectUsageError
from protean.fields import Field
from protean.utils.reflection import declared_fields

if TYPE_CHECKING:
    from protean.core.value_object import BaseValueObject


class _ShadowField(Field):
    """Shadow Attribute Field to back Value Object Fields"""

    # ``value`` is assigned externally by ``ValueObject._set_embedded_values``
    # (it mirrors the corresponding value-object field value); declare it so
    # both checkers see the dynamic attribute.
    value: Any

    def __init__(
        self,
        owner: "ValueObject",
        field_name: str,
        field_obj: Field,
        **kwargs: Any,
    ) -> None:
        """Preserve link to owner, and original field type for later reference"""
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
        """Override `__set__` to update owner field and silently fail to update values.
        When the value object's value is set, the embedded fields will be automatically filled.
        """

    @override
    def __delete__(self, instance: Any) -> None:
        """Nullify values and linkages"""
        self._reset_values(instance)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Pass through without validation.

        Shadow fields are populated by ValueObject._set_embedded_values()
        which writes directly to instance.__dict__, bypassing __set__/_load.
        The value object's own fields handle validation, so shadow fields
        don't need independent type checking.
        """
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Return JSON-compatible value of self"""
        raise NotImplementedError

    def _reset_values(self, instance: Any) -> None:
        """Reset all associated values and clean up dictionary items"""
        instance.__dict__.pop(self.field_name, None)


class ValueObject(Field):
    """
    Represents a field that holds a value object.

    This field is used to embed a value object within an entity. It provides
    functionality to handle the value object's fields and their values.

    Args:
        value_object_cls (class): The class of the value object to be embedded.

    Attributes:
        embedded_fields (dict): A dictionary that holds the embedded fields of the value object.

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
        """Validate that the value object class is a subclass of BaseValueObject"""
        from protean.core.value_object import BaseValueObject  # noqa: PLC0415

        if not issubclass(value_object_cls, BaseValueObject):
            raise IncorrectUsageError(
                f"`{value_object_cls.__name__}` is not a valid Value Object "
                "and cannot be embedded in a Value Object field"
            )
        return value_object_cls

    @property
    def value_object_cls(self) -> "type[BaseValueObject] | str":
        return self._value_object_cls

    def _resolve_to_cls(
        self,
        domain: Any,
        value_object_cls: "type[BaseValueObject]",
        owner_cls: Any,
    ) -> None:
        assert isinstance(self._value_object_cls, str)

        # Validate the class being passed is a subclass of BaseValueObject
        self._validate_value_object_cls(value_object_cls)

        self._value_object_cls = value_object_cls

        self._construct_embedded_fields()

        # Refresh attribute name, now that we know `value_object_cls` class
        self.attribute_name = self.get_attribute_name()

    @property
    @lru_cache
    def embedded_fields(self) -> dict[str, _ShadowField]:
        """Property to retrieve embedded fields"""
        if len(self._embedded_fields) == 0:
            self._construct_embedded_fields()

        return self._embedded_fields

    def _construct_embedded_fields(self) -> None:
        """Construct embedded fields"""
        # By the time embedded fields are constructed, the string forward-ref
        # has been resolved to a concrete value-object class by ``_resolve_to_cls``.
        assert not isinstance(self._value_object_cls, str)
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
                # VO is associated with an aggregate/entity
                if self.field_name is not None:
                    # A shadow field is always constructed with a concrete
                    # ``field_name`` (see ``_ShadowField.__init__``).
                    assert embedded_field.field_name is not None
                    # Refresh underlying embedded field names
                    embedded_field.attribute_name = (
                        self.field_name + "_" + embedded_field.field_name
                    )
                else:
                    # VO is being used standalone
                    embedded_field.attribute_name = embedded_field.field_name

    @override
    def __set_name__(self, entity_cls: type, name: str) -> None:
        super().__set_name__(entity_cls, name)

    def get_shadow_fields(self) -> list[tuple[str | None, _ShadowField]]:
        """Return shadow field
        Primarily used during Entity initialization to register shadow field"""
        return [
            (field.attribute_name, field) for field in self.embedded_fields.values()
        ]

    @override
    def _cast_to_type(self, value: Any) -> Any:
        # The string forward-ref has been resolved to a concrete class by the
        # time values are cast (see ``_resolve_to_cls``).
        assert not isinstance(self._value_object_cls, str)

        # If the supplied value is a dict, reconstruct value object
        if isinstance(value, dict):
            value = self._value_object_cls(**value)

        if not isinstance(value, self._value_object_cls):
            self.fail("invalid", value=value)
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Return JSON-compatible value of self"""
        return (
            {
                field_name: shadow_field_obj.field_obj.as_dict(
                    getattr(value, field_name, None)
                )
                for field_name, shadow_field_obj in self.embedded_fields.items()
            }
            # Presence is identity, not truthiness: an all-default VO
            # (e.g. all zeros) is falsy per ``__bool__`` but was explicitly set,
            # so it must serialize to its dict rather than to ``None``.
            if value is not None
            else None
        )

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        """Override `__set__` to coordinate between value object and its embedded fields"""
        value = self._load(value)

        # Identity, not truthiness — see ``as_dict``. ``if value`` would
        # reset an all-default (falsy) VO, erasing "all-defaults" vs "never set".
        if value is not None:
            # Check if the reference object has been saved. Otherwise, throw ValueError
            self._set_own_value(instance, value)
            self._set_embedded_values(instance, value)
        else:
            self._reset_values(instance)

        # Mark Entity as Dirty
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
        """Reset all associated values and clean up dictionary items"""
        self._set_own_value(instance, None)
        self._set_embedded_values(instance, None)


class ValueObjectFromEntity(ValueObject):
    """Field descriptor that auto-generates a Value Object from an Entity class.

    Thin convenience wrapper over ``value_object_from_entity()`` -- instead of
    creating the VO class yourself, this descriptor derives it from the entity
    at class-body evaluation time::

        class PlaceOrder(BaseCommand):
            items: List(content_type=ValueObjectFromEntity(OrderItem))
    """

    def __init__(self, entity_cls: type, **kwargs: Any) -> None:
        from protean.core.value_object import value_object_from_entity  # noqa: PLC0415

        vo_cls = value_object_from_entity(entity_cls)
        super().__init__(value_object_cls=vo_cls, **kwargs)
