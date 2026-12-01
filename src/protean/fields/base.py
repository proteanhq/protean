"""Module for defining base Field class"""

import enum
from abc import ABCMeta, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar

from typing_extensions import override

from protean import exceptions
from protean.fields.mixins import FieldDescriptorMixin
from protean.utils import _normalize_deprecated

MISSING_ERROR_MESSAGE = (
    "ValidationError raised by `{class_name}`, but error key `{key}` does "
    "not exist in the `error_messages` dictionary."
)

# Values treated as "empty": they trigger the ``required`` check and short-circuit
# per-field validators (validators must not run on an omitted optional field).
# Shared with the Pydantic-based field system in ``spec.py`` so both stay aligned.
EMPTY_VALUES: tuple[Any, ...] = (None, "", [], (), {})


def normalize_field_renamed_from(
    value: str | list[str] | tuple[str, ...] | None,
) -> list[str] | None:
    """Normalize the ``renamed_from`` field parameter to a list of aliases.

    Accepts:
    - ``None`` / empty → ``None``
    - ``"old_name"`` (single alias) → ``["old_name"]``
    - ``["a", "b"]`` / ``("a", "b")`` (aliases) → ``["a", "b"]``

    Each alias must be a non-empty string. Raises :class:`TypeError` when
    ``value`` is not a string, list or tuple, and :class:`ValueError` when an
    alias is not a non-empty string.
    """
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    elif isinstance(value, (list, tuple)):
        value = list(value)
    else:
        raise TypeError(
            f"Invalid `renamed_from` value: {value!r}. "
            "Expected a field-name string or a list of field-name strings."
        )

    aliases: list[str] = []
    for alias in value:
        if not isinstance(alias, str) or not alias:
            raise ValueError(
                f"Invalid `renamed_from` alias: {alias!r}. "
                "Each alias must be a non-empty field-name string."
            )
        aliases.append(alias)
    return aliases or None


class FieldBase:
    """Base class for all Protean fields.

    For now, this is a marker class to support later attribute discovery.
    """

    _auto_generated: bool = False


class Field(FieldBase, FieldDescriptorMixin, metaclass=ABCMeta):
    """Base class for all fields in Protean.

    A field is a descriptor on a domain element such as an entity or an
    aggregate. Setting a value on an instance validates it and converts it to
    the field's type. A value that fails raises `ValidationError`.

    Args:
        referenced_as: Name of the attribute in the data store.
        description: Human-readable description of the field.
        identifier: Whether this field is the element's identity. An
            identifier field is always required and unique.
        default: Default value, or a callable that returns one.
        required: Whether a value must be present.
        unique: Whether the value must be unique in the repository.
        choices: An Enum class, or a list or tuple, of the allowed values.
        validators: Callables that validate the value.
        error_messages: Messages keyed by error code. They replace the
            default message for that code.
        deprecated: Marks the field as deprecated. Either a version string
            such as `"0.15"`, or a dict with a `since` key and an optional
            `removal` key.
        renamed_from: An old name, or a list of old names, for this field. A
            stored payload that uses an old name loads into this field.
    """

    default_error_messages: ClassVar[dict[str, str]] = {
        "invalid": "Value is not a valid type for this field.",
        "unique": "{entity_name} with {field_name} '{value}' is already present.",
        "required": "is required",
        "invalid_choice": "Value `{value!r}` is not a valid choice. "
        "Must be among {choices!r}",
    }

    # Default validators for a Field
    default_validators: ClassVar[list[Callable[..., Any]]] = []

    # These values will trigger the self.required check.
    empty_values: tuple[Any, ...] = EMPTY_VALUES

    def __init__(
        self,
        referenced_as: str | None = None,
        description: str | None = None,
        identifier: bool = False,
        default: Any = None,
        required: bool = False,
        unique: bool = False,
        choices: type[enum.Enum] | list[Any] | tuple[Any, ...] | None = None,
        validators: Iterable[Callable[..., Any]] = (),
        error_messages: dict[str, str] | None = None,
        deprecated: str | dict[str, Any] | None = None,
        renamed_from: str | list[str] | tuple[str, ...] | None = None,
    ):
        # Pass to FieldDescriptorMixin for initialization
        super().__init__(referenced_as=referenced_as, description=description)

        self.identifier = identifier
        self.default = default
        self.deprecated = _normalize_deprecated(deprecated)
        # Old field name(s) this field was renamed from. Resolved at
        # deserialization time so a stored payload written under the old key
        # loads into this field without an upcaster.
        self.renamed_from = normalize_field_renamed_from(renamed_from)

        # Indicates if field values need to be unique within the repository
        # always True for identifier field
        self.unique = True if self.identifier else unique

        # Indicates if this field is required, always True for identifier field
        self.required = True if self.identifier else required

        # Set the choices for this field
        self.choices = choices

        self._validators = validators

        # Collect default error message from self and parent classes
        messages: dict[str, str] = {}
        for cls in reversed(self.__class__.__mro__):
            messages.update(getattr(cls, "default_error_messages", {}))
        messages.update(error_messages or {})
        self.error_messages = messages

    def _generic_param_values_for_repr(self) -> list[str]:
        """Return the generic parameter values for the Field's repr"""
        values = []
        if self.description:
            values.append(f"description='{self.description}'")
        if self.identifier:
            values.append("identifier=True")
        if not self.identifier and self.required:
            values.append("required=True")
        if self.referenced_as:
            values.append(f"referenced_as='{self.referenced_as}'")
        if self.default is not None:
            # If default is a callable, use its name
            if callable(self.default):
                values.append(f"default={self.default.__name__}")
            else:
                if isinstance(self.default, str):
                    values.append(f"default='{self.default}'")
                else:
                    values.append(f"default={self.default}")
        return values

    @override
    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            + ", ".join(self._generic_param_values_for_repr())
            + ")"
        )

    @override
    def __get__(self, instance: Any, owner: Any) -> Any:
        if hasattr(instance, "__dict__"):
            return instance.__dict__.get(self.field_name)

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        value = self._load(value)

        # The hasattr check is necessary to avoid running invariant checks on unrelated elements
        if (
            instance._initialized
            and hasattr(instance, "_root")
            and instance._root is not None
        ):
            instance._root._precheck()  # Trigger validations from the top

        instance.__dict__[self.field_name] = value

        # The hasattr check is necessary to avoid running invariant checks on unrelated elements
        if (
            instance._initialized
            and hasattr(instance, "_root")
            and instance._root is not None
        ):
            instance._root._postcheck()  # Trigger validations from the top

        # Mark Entity as Dirty
        if hasattr(instance, "state_"):
            instance.state_.mark_changed()

    @override
    def __delete__(self, instance: Any) -> None:
        instance.__dict__.pop(self.field_name, None)

    def fail(self, key: str, **kwargs: Any) -> None:
        """A helper method that simply raises a `ValidationError`."""
        try:
            msg = self.error_messages[key]
        except KeyError as e:
            class_name = self.__class__.__name__
            msg = MISSING_ERROR_MESSAGE.format(class_name=class_name, key=key)
            raise exceptions.ValidationError({key: [msg]}) from e

        # Format message with supplied arguments
        msg = msg.format(**kwargs)

        # If a field is being used by itself (not owned by an entity/aggregate),
        #   it's field_name will be blank.
        field_name = self.field_name or "unlinked"
        raise exceptions.ValidationError({field_name: [msg]})

    @property
    def validators(self) -> list[Callable[..., Any]]:
        """
        Some validators can't be created at field initialization time.
        This method provides a way to handle such default validators.
        """
        return [*self.default_validators, *self._validators]

    @abstractmethod
    def _cast_to_type(self, value: Any) -> Any:
        """
        Abstract method to validate and convert the value passed to native type.
        All subclasses must implement this method.
        Raise a :exc:`ValidationError` if validation does not succeed.
        """

    @abstractmethod
    def as_dict(self, value: Any) -> Any:
        """Return JSON-compatible value of field"""

    def _run_validators(self, value: Any) -> None:
        """Perform validation on ``value``. Raise a :exc:`ValidationError` if
        validation does not succeed.

        A validator signals failure by raising ``ValidationError`` or
        ``ValueError``. Both are reported under the field name.
        """
        if value in self.empty_values:
            return

        errors: dict[str, list[str]] = {}
        codes: list[str] = []
        field_name = self.field_name or "unlinked"
        for validator in self.validators:
            try:
                validator(value)
            except exceptions.ValidationError as err:
                merge_field_messages(
                    errors, flatten_field_messages(field_name, err.messages)
                )
                codes.extend(err.codes)
            except ValueError as err:
                merge_field_messages(errors, {field_name: [str(err)]})

        if errors:
            raise exceptions.ValidationError(errors, codes=codes)

    def _clone(self) -> "Field":
        """
        Clone the field with all its attributes.

        :return: Cloned Field object
        """
        return self.__class__(
            referenced_as=self.referenced_as,
            description=self.description,
            identifier=self.identifier,
            default=self.default,
            required=self.required,
            unique=self.unique,
            choices=self.choices,
            validators=self._validators,
            error_messages=self.error_messages,
            deprecated=self.deprecated,
            renamed_from=self.renamed_from,
        )

    def _load(self, value: Any) -> Any:
        """
        Load the value for the field, run validators and return the value.
        Subclasses can override this to provide custom load logic.

        :param value: value of the field

        """

        # Check if value is one among recognized empty values, or is False (for complex objects)
        if value in self.empty_values:
            resolved, value = _load_empty_value(self, value)
            if resolved:
                return value

        # If choices exist then validate that value is be one of the choices
        if self.choices:
            value = _check_choices(self, self.choices, value)

        # Cast and Validate the value for this Field
        value = self._cast_to_type(value)

        # Call the rest of the validators defined for this Field
        self._run_validators(value)

        return value


class _FieldValidatorError(ValueError):
    """A field validator's ``ValidationError``, re-raised as a ``ValueError``.

    Pydantic maps a ``ValueError`` from a field's validator to that field.
    This subclass carries the validator's ``messages`` (or the ``error``
    string set on the validator, which replaces them) and its ``codes``, so
    the converter can rebuild them under the field's name.
    """

    def __init__(self, messages: Any, codes: list[str]) -> None:
        super().__init__(messages if isinstance(messages, str) else str(messages))
        self.messages = messages
        self.codes = codes


def flatten_field_messages(field_name: str, messages: Any) -> dict[str, list[str]]:
    """Return a validator's ``messages`` as ``{key: [message, ...]}`` for one field.

    A string or a list of strings goes under ``field_name``. A dict has each
    key joined to ``field_name`` with a dot, and a dict nested inside it, or
    inside a list, is flattened the same way: ``{"code": {"inner": ["m"]}}``
    on ``b`` gives ``{"b.code.inner": ["m"]}``.

    The result is never empty: an empty dict or list goes under
    ``field_name`` as its string form, so a validator that raised always
    fails its field.
    """
    flat: dict[str, list[str]] = {}
    if isinstance(messages, Mapping):
        for key, value in messages.items():
            merge_field_messages(
                flat, flatten_field_messages(f"{field_name}.{key}", value)
            )
    elif isinstance(messages, (list, tuple)):
        for message in messages:
            if isinstance(message, Mapping):
                merge_field_messages(flat, flatten_field_messages(field_name, message))
            else:
                flat.setdefault(field_name, []).append(str(message))
    if not flat:
        flat[field_name] = [str(messages)]
    return flat


def merge_field_messages(
    into: dict[str, list[str]], messages: Mapping[str, list[str]]
) -> None:
    """Append each list in ``messages`` to the list under the same key in ``into``."""
    for key, values in messages.items():
        into.setdefault(key, []).extend(values)


# ---------------------------------------------------------------------------
# Module-level functions, so no new private name lands on ``Field`` where a
# subclass could override it.
# ---------------------------------------------------------------------------
def _load_empty_value(field: Field, value: Any) -> tuple[bool, Any]:
    """Resolve an empty ``value`` for ``field``.

    Returns ``(True, result)`` when ``Field._load`` should return ``result``
    as is, and ``(False, value)`` when the empty value still goes through the
    choice check, the cast and the validators.

    Raises ``ValidationError`` when ``field`` is required and has no default.
    """
    # If a default has been set for the field return it
    if field.default is not None:
        default = field.default
        return True, default() if callable(default) else default

    # If no default is set and this field is required
    if field.required:
        field.fail("required")

    # A None value is returned as is, as we do not want to run validations
    # against it. Any other empty value goes on to the choice check, the cast
    # and the validators.
    elif value is None:
        return True, value

    return False, value


def _check_choices(
    field: Field,
    allowed: type[enum.Enum] | list[Any] | tuple[Any, ...],
    value: Any,
) -> Any:
    """Fail unless ``value`` (or each item of a list/tuple value) is one of
    ``allowed``, and return the value. When ``allowed`` is an Enum class, a
    member of it is replaced by its ``.value``."""
    choices: list[Any] | tuple[Any, ...]
    # A list/tuple of choices is used as-is; otherwise it is an Enum class
    if isinstance(allowed, (list, tuple)):
        choices = allowed
    else:
        enum_cls = allowed
        choices = [item.value for item in enum_cls]

        # Check if value is an Enum instance
        if isinstance(value, enum_cls):
            value = value.value

    value_list = [value] if not isinstance(value, (list, tuple)) else value

    for v in value_list:
        if v not in choices:
            field.fail("invalid_choice", value=v, choices=choices)

    return value
