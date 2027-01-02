"""Base classes and message helpers for descriptor fields."""

import enum
from abc import ABCMeta, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar, override

from protean import exceptions
from protean.fields.mixins import FieldDescriptorMixin, refuse_unknown_options
from protean.utils import _normalize_deprecated, _with_article

MISSING_ERROR_MESSAGE = (
    "ValidationError raised by `{class_name}`, but error key `{key}` does "
    "not exist in the `error_messages` dictionary."
)

# An empty value triggers the ``required`` check and skips the field's validators,
# which must not run on an omitted optional field. ``spec.py`` uses the same tuple,
# so both field systems treat the same values as empty.
EMPTY_VALUES: tuple[Any, ...] = (None, "", [], (), {})

# The error text when a ``datetime.time`` field, or a filter on one, gets a value
# with a ``tzinfo``.
AWARE_TIME_MESSAGE = (
    "A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive "
    "`time`, and keep the time zone in a field of its own"
)


def normalize_field_renamed_from(
    value: str | list[str] | tuple[str, ...] | None,
) -> list[str] | None:
    """Return the ``renamed_from`` field option as a list of old names.

    ``None`` or an empty list gives ``None``. A string gives a list of one name. A
    list or tuple gives a list of its names.

    Raises:
        TypeError: ``value`` is not a string, list or tuple.
        ValueError: A name is not a non-empty string.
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


class _FieldBase:
    """Base class for all Protean fields.

    Attribute discovery finds a field by checking for this class.
    """

    #: The words an error message calls the field by, when its class is private.
    noun: ClassVar[str | None] = None
    _auto_generated: bool = False
    # Whether a ``@computed`` method gives the field its value.
    computed: bool = False


class _Field(_FieldBase, FieldDescriptorMixin, metaclass=ABCMeta):
    """Base class for all fields in Protean.

    A field is a descriptor on a domain element such as an entity or an
    aggregate. Setting a value on an instance validates it and converts it to
    the field's type. A value that fails raises `ValidationError`.

    Args:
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

    Raises:
        TypeError: A removed or unknown keyword is passed.
    """

    default_error_messages: ClassVar[dict[str, str]] = {
        "invalid": "Value is not a valid type for this field.",
        "unique": "{entity_name} with {field_name} '{value}' is already present.",
        "required": "is required",
        "invalid_choice": "Value `{value!r}` is not a valid choice. "
        "Must be among {choices!r}",
    }

    default_validators: ClassVar[list[Callable[..., Any]]] = []

    empty_values: tuple[Any, ...] = EMPTY_VALUES

    # Whether the author wrote ``unique=True``, which an identifier implies. A
    # subclass that skips ``_Field.__init__`` keeps this default.
    _declared_unique: bool = False

    def __init__(
        self,
        *,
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
        **unknown: Any,
    ):
        refuse_unknown_options(type(self).__name__, unknown)
        super().__init__(description=description)

        self.identifier = identifier
        self.default = default
        self.deprecated = _normalize_deprecated(deprecated)
        self.renamed_from = normalize_field_renamed_from(renamed_from)
        self._declared_unique = unique
        self.unique = True if self.identifier else unique
        self.required = True if self.identifier else required
        self.choices = choices
        # The field runs its validators on every value, so it keeps a list: a
        # caller's iterator yields them once.
        self._validators = list(validators)

        messages: dict[str, str] = {}
        for cls in reversed(self.__class__.__mro__):
            messages.update(getattr(cls, "default_error_messages", {}))
        messages.update(error_messages or {})
        self.error_messages = messages

    def _generic_param_values_for_repr(self) -> list[str]:
        values = []
        if self.description:
            values.append(f"description='{self.description}'")
        if self.identifier:
            values.append("identifier=True")
        if not self.identifier and self.required:
            values.append("required=True")
        if self.default is not None:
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

        # The ``hasattr`` check keeps invariant checks off elements that have no
        # aggregate root.
        if (
            instance._initialized
            and hasattr(instance, "_root")
            and instance._root is not None
        ):
            instance._root._precheck()

        instance.__dict__[self.field_name] = value

        if (
            instance._initialized
            and hasattr(instance, "_root")
            and instance._root is not None
        ):
            instance._root._postcheck()

        if hasattr(instance, "state_"):
            instance.state_._mark_changed()

    @override
    def __delete__(self, instance: Any) -> None:
        instance.__dict__.pop(self.field_name, None)

    def fail(self, key: str, **kwargs: Any) -> None:
        """Raise ``ValidationError`` with the ``key`` message, formatted by ``kwargs``.

        The error is keyed by the field name, or by ``"unlinked"`` for a field that
        belongs to no element. A ``key`` missing from ``error_messages`` raises
        ``ValidationError`` under that key.
        """
        try:
            msg = self.error_messages[key]
        except KeyError as e:
            class_name = self.__class__.__name__
            msg = MISSING_ERROR_MESSAGE.format(class_name=class_name, key=key)
            raise exceptions.ValidationError({key: [msg]}) from e

        msg = msg.format(**kwargs)
        field_name = self.field_name or "unlinked"
        raise exceptions.ValidationError({field_name: [msg]})

    @property
    def validators(self) -> list[Callable[..., Any]]:
        """Return the class's default validators, then the field's own validators.

        Some default validators cannot be built when the field is created, so the list
        is built on each access.
        """
        return [*self.default_validators, *self._validators]

    @abstractmethod
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` converted to the field's type.

        Raises:
            ValidationError: ``value`` cannot be converted.
        """

    @abstractmethod
    def as_dict(self, value: Any) -> Any:
        """Return ``value`` in a JSON-compatible form."""

    def _run_validators(self, value: Any) -> None:
        """Run the field's validators on a non-empty ``value``.

        A validator fails by raising ``ValidationError`` or ``ValueError``.

        Raises:
            ValidationError: One or more validators failed. It holds every message,
                keyed under the field name.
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

    def _clone(self) -> "_Field":
        return self.__class__(
            description=self.description,
            identifier=self.identifier,
            default=self.default,
            required=self.required,
            unique=self._declared_unique,
            choices=self.choices,
            validators=self._validators,
            error_messages=self.error_messages,
            deprecated=self.deprecated,
            renamed_from=self.renamed_from,
        )

    def _load(self, value: Any) -> Any:
        """Return ``value`` after the empty check, choice check, cast and validators.

        A subclass overrides it to change how a value loads.

        Raises:
            ValidationError: ``value`` fails one of the checks.
        """
        if value in self.empty_values:
            resolved, value = _load_empty_value(self, value)
            if resolved:
                return value

        if self.choices:
            value = _check_choices(self, self.choices, value)

        value = self._cast_to_type(value)
        self._run_validators(value)

        return value


class _FieldValidatorError(ValueError):
    """A field validator's ``ValidationError``, re-raised as a ``ValueError``.

    Pydantic maps a ``ValueError`` from a field's validator to that field.
    This subclass carries the validator's ``messages`` (or the ``error``
    string set on the validator, which replaces them), its ``codes`` and its
    ``location``, so the converter can rebuild them under the field's name.
    """

    def __init__(
        self, messages: Any, codes: list[str], location: str | None = None
    ) -> None:
        super().__init__(messages if isinstance(messages, str) else str(messages))
        self.messages = messages
        self.codes = codes
        self.location = location


def dict_refusal_message(cls: Any, value: Mapping[Any, Any]) -> str:
    """Return the message for a dict or other mapping given where an object of ``cls`` is expected."""
    # ``from_dict`` takes only a dict.
    given, argument = (
        ("a dict", "...") if isinstance(value, dict) else ("a mapping", "dict(...)")
    )
    if _has_no_instances(cls):
        return (
            f"Expected a value object and got {given}. "
            f"Build it with from_dict({argument}) of its own class."
        )
    name = cls.__name__
    return (
        f"Expected {_with_article(name)} object and got {given}. "
        f"Build it with {name}.from_dict({argument})."
    )


def _has_no_instances(cls: Any) -> bool:
    """Return whether ``cls`` is an abstract value object or the base class of them all."""
    from protean.core.value_object import ValueObject  # noqa: PLC0415

    return cls is ValueObject or (issubclass(cls, ValueObject) and cls.meta_.abstract)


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


# A subclass could override a private name on ``_Field``. The helpers below are
# module functions for that reason.
def _load_empty_value(field: _Field, value: Any) -> tuple[bool, Any]:
    """Resolve an empty ``value`` for ``field``.

    Returns ``(True, result)`` when ``_Field._load`` should return ``result`` as is.
    Returns ``(False, value)`` when the empty value still goes through the choice
    check, the cast and the validators. ``None`` on an optional field with no default
    returns as is.

    Raises:
        ValidationError: ``field`` is required and has no default.
    """
    if field.default is not None:
        default = field.default
        return True, default() if callable(default) else default

    if field.required:
        field.fail("required")
    elif value is None:
        return True, value

    return False, value


def _check_choices(
    field: _Field,
    allowed: type[enum.Enum] | list[Any] | tuple[Any, ...],
    value: Any,
) -> Any:
    """Return ``value`` after checking it against ``allowed``.

    A list or tuple ``value`` is checked item by item. When ``allowed`` is an Enum
    class, a member of it becomes its ``.value``.

    Raises:
        ValidationError: A value is not among the choices.
    """
    choices: list[Any] | tuple[Any, ...]
    if isinstance(allowed, (list, tuple)):
        choices = allowed
    else:
        enum_cls = allowed
        choices = [item.value for item in enum_cls]
        if isinstance(value, enum_cls):
            value = value.value

    value_list = [value] if not isinstance(value, (list, tuple)) else value

    for v in value_list:
        if v not in choices:
            field.fail("invalid_choice", value=v, choices=choices)

    return value
