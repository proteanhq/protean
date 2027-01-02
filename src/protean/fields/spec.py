"""``FieldSpec``, a field declaration, and its translation into Pydantic annotations."""

import ast
import base64
import contextlib
import copy
import datetime as _dt
import decimal
import functools
import inspect
import itertools
import json
import math
import operator
import re
import reprlib
import string
import sys
import threading
import types
import warnings
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from enum import Enum
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    ForwardRef,
    Literal,
    NamedTuple,
    Never,
    NewType,
    Optional,
    Self,
    TypeAliasType,
    TypedDict,
    TypeGuard,
    Union,
    final,
    get_args,
    get_origin,
    overload,
    override,
)
from uuid import UUID

from annotated_types import GroupedMetadata, MaxLen, MinLen
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    GetCoreSchemaHandler,
    PydanticUndefinedAnnotation,
    PydanticUserError,
    TypeAdapter,
    ValidationInfo,
)
from pydantic import Field as PydanticField
from pydantic import ValidationError as PydanticValidationError
from pydantic._internal._decorators import (
    DecoratorInfos,
    FieldValidatorDecoratorInfo,
    PydanticDescriptorProxy,
    ValidatorDecoratorInfo,
)
from pydantic._internal._model_construction import unpack_lenient_weakvaluedict
from pydantic.fields import FieldInfo
from pydantic_core import (
    CoreSchema,
    PydanticCustomError,
    PydanticKnownError,
    PydanticUndefined,
)

from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.exceptions import ValidationError as ProteanValidationError
from protean.fields import ir_mapping
from protean.fields.association import Association, _Reference, _ReferenceField
from protean.fields.base import (
    AWARE_TIME_MESSAGE,
    EMPTY_VALUES,
    _FieldBase,
    _FieldValidatorError,
    normalize_field_renamed_from,
)
from protean.fields.conversion import Conversion, callable_name
from protean.fields.embedded import _RefusesDict, holds_value_object, refuse_dicts
from protean.fields.legal_types import (
    _is_json_dict,
    _is_json_list,
    _is_json_union,
    check_annotation,
    check_conversion_callable,
    check_element_reference,
    is_custom_class,
    read_stored_type,
    refuse_association_field,
    refuse_pydantic_default,
)
from protean.fields.mixins import (
    REMOVED_REFERENCED_AS,
    refuse_referenced_as,
    refuse_unknown_options,
)
from protean.fields.naive_time import read_naive_time, validator_that_applies
from protean.fields.shared_names import (
    NameScope,
    QuotedName,
    quoted_names,
    quoted_texts,
    scope_of,
    settle_names,
)
from protean.fields.timedelta_text import (
    TIMEDELTA_ADAPTER,
    refuse_ambiguous_timedelta,
)
from protean.fields.tracked import is_dict, is_list, is_set
from protean.fields.validators import PatternValidator
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    FALSY_FLAG_SPELLINGS,
    TRUTHY_FLAG_SPELLINGS,
    DomainObjects,
    _generate_identity,
    _normalize_deprecated,
    _utc_datetime,
    _utc_datetime_each,
)
from protean.utils.class_form import FRAMEWORK_BUILT, MixinDeclaration
from protean.utils.container import Element
from protean.utils.globals import _domain_now, current_domain
from protean.utils.reflection import _ID_FIELD_NAME

if sys.version_info >= (3, 14):  # pragma: no branch
    import annotationlib


@final
class _UNSET_TYPE:
    """Mark a field declared with no default."""

    _instance: "_UNSET_TYPE | None" = None

    @override
    def __new__(cls) -> "_UNSET_TYPE":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @override
    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


_UNSET = _UNSET_TYPE()

# When Protean sets a ``timestamp`` field: at construction, or at each save too.
TimeRole = Literal["create", "save"]
_TIME_ROLES: tuple[TimeRole, ...] = ("create", "save")


class FieldSpec:
    """Carry a field's declared type and options until its class is built.

    A ``FieldSpec`` records a type and its options, such as
    ``FieldSpec(str, max_length=50)``. During class creation, ``resolve_fieldspecs`` turns it into a Pydantic
    ``Annotated[type, Field(...)]`` annotation and drops it from the class. A
    ``FieldSpec`` is not a descriptor.

    Declaring ``required=True`` together with a default emits a warning: the field
    keeps the default, so it is not required.

    Args:
        python_type: The type of the field's value.
        field_kind: The kind that adapters read to choose storage, such as
            ``"text"`` for a field with no length limit.
        required: Whether a value must be present. A required string field also
            rejects an empty string.
        default: A value. A callable is called for each instance that gets no
            value, and its return value is the default. A list or dict default is
            copied for each instance.
        default_factory: A function of no arguments that returns the default.
        identifier: Whether the field is the element's identity.
        unique: Whether the value must be unique in the repository.
        choices: An Enum class, or a list or tuple, of the allowed values. Each
            value must be of exactly ``python_type``, except on a status field.
            The class that holds the field checks it when it is created.
        description: A description of the field.
        max_length: The most characters a string allows, the most items a list
            or set holds, or the most keys a dict holds.
        min_length: The fewest characters a string allows, the fewest items a
            list or set holds, or the fewest keys a dict holds.
        max_value: The highest value allowed.
        min_value: The lowest value allowed.
        greater_than: A value the field's value must be greater than. The
            bound itself fails.
        less_than: A value the field's value must be less than. The bound
            itself fails.
        precision: The total number of digits of a ``Decimal``. It needs a
            ``scale``.
        scale: The number of digits after the decimal point of a ``Decimal``.
            It needs a ``precision``.
        content_type: The item type of a list field.
        sanitize: For a string or text field: ``True`` cleans HTML out of the
            value with ``bleach`` before storing it. Without ``bleach``
            installed, the value stays raw. ``False`` stores the raw input.
            ``None`` follows the domain's ``[field_defaults] sanitize`` setting,
            which is off by default.
        validators: Callables that check the value. A validator fails by raising
            ``ValidationError``.
        error_messages: Texts that replace the default message of a check,
            keyed by the name of the argument that declares the check, such as
            ``max_length`` or ``unique``. ``required`` covers a missing value,
            ``None`` and an empty value the field refuses. ``type`` covers any
            other failure on the value, except a ``validators`` failure. A
            text may name its own key in braces, as in ``"At most
            {max_length}"``, and ``{{`` and ``}}`` write a literal brace. Texts
            under ``required``, ``type``, ``unique`` and ``frozen`` take no
            placeholder.
            The class that holds the field refuses a key for a check the field
            does not declare.
        transitions: For a status field: a map from each state to the states it
            may change to. An empty map makes every state terminal.
        deprecated: Marks the field as deprecated. Either a version string, or a
            dict with a ``since`` key and an optional ``removal`` key.
        renamed_from: An old name, or a list of old names, for the field. A stored
            payload that uses an old name loads into this field. No upcaster is
            needed.
        pattern: For a string field: a regular expression the whole value must
            match. The check runs after ``sanitize``, and a ``None`` value skips
            it.
        init: ``False`` marks a field that the class's own methods set.
        frozen: ``True`` refuses every assignment to the field after the
            element is built, except from an ``@apply`` handler of the
            element's own aggregate.
        time_role: ``"create"`` or ``"save"`` for a field declared with
            ``timestamp(on=...)``, and ``None`` for any other field. Protean
            fills a time-role field from the domain clock when the
            constructor gets no value for it, and refreshes a ``"save"``
            field before each save.
        conversion: The converter, the serializer and the stored type of a
            field declared with ``field(converter=..., serializer=...)``.

    Raises:
        ValidationError: ``min_value``, ``max_value``, ``greater_than`` or ``less_than`` is
            NaN or infinite, a
            ``decimal.Decimal`` or numeric string too large for a float where
            the IR writes it as one, or an integer with more digits than Python
            writes as text.
        IncorrectUsageError: Both ``default`` and ``default_factory`` are passed,
            or ``default_factory`` is not callable.
        TypeError: A removed or unknown keyword is passed.
    """

    # The ``auto`` factory sets this marker through its declaration. It keeps
    # the annotation-driven factory distinct from a ``FieldSpec`` of the same kind.
    _annotated_auto: bool
    # Set on a field its annotation declares, with or without ``field()``. It
    # keeps such a field distinct from one declared with a ``FieldSpec``.
    _from_annotation: bool
    # A spec built from an annotation sets both. ``_default_is_value`` passes a
    # callable ``default`` to Pydantic as a value. ``_accepts_none`` records the
    # annotation's ``| None``, and ``None`` leaves the choice to ``resolve_type``.
    _default_is_value: bool
    _accepts_none: bool | None
    # ``_spec_from_annotation`` turns ``default=None`` on a ``T | None`` field
    # into no default. This records the declared ``None`` for
    # ``_check_frozen_init_false``.
    _none_default: bool

    referenced_as = REMOVED_REFERENCED_AS

    def __init__(
        self,
        python_type: type,
        *,
        field_kind: str = "standard",
        required: bool = False,
        default: Any = _UNSET,
        default_factory: Callable[[], Any] | None = None,
        identifier: bool = False,
        unique: bool = False,
        choices: type[Enum] | list[Any] | tuple[Any, ...] | None = None,
        description: str = "",
        max_length: int | None = None,
        min_length: int | None = None,
        max_value: float | decimal.Decimal | None = None,
        min_value: float | decimal.Decimal | None = None,
        precision: int | None = None,
        scale: int | None = None,
        content_type: Any = None,
        sanitize: bool | None = None,
        validators: Iterable[Callable[..., Any]] = (),
        error_messages: dict[str, str] | None = None,
        transitions: Mapping[Any, Iterable[Any]] | None = None,
        deprecated: str | dict[str, Any] | None = None,
        renamed_from: str | list[str] | tuple[str, ...] | None = None,
        greater_than: float | decimal.Decimal | None = None,
        less_than: float | decimal.Decimal | None = None,
        pattern: str | None = None,
        init: bool = True,
        frozen: bool = False,
        time_role: TimeRole | None = None,
        conversion: Conversion | None = None,
        **unknown: Any,
    ) -> None:
        refuse_unknown_options("FieldSpec", unknown)
        self.python_type = python_type
        self.conversion = conversion
        self.field_kind = field_kind
        self.required = required
        _check_one_default(default, default_factory)
        self.default = default
        self.default_factory = default_factory
        self.identifier = identifier
        self.unique = unique
        # The class-creation type check and ``resolve_type`` each read the
        # choices, so a one-pass iterable, such as a generator, is kept as a tuple.
        if isinstance(choices, Iterator):
            choices = tuple(choices)
        self.choices = _utc_datetime_choices(python_type, choices)
        self.description = description
        self.max_length = max_length
        self.min_length = min_length
        self.max_value = max_value
        self.min_value = min_value
        self.greater_than = greater_than
        self.less_than = less_than
        self.pattern = pattern
        self.init = init
        # ``field()`` passes only ``frozen=True``. The legacy form takes any
        # value, so a truthy non-bool such as ``1`` does not freeze the field.
        self.frozen = frozen is True
        self.time_role = time_role
        self.precision = precision
        self.scale = scale
        self.content_type = content_type
        self.sanitize = sanitize
        self.validators = list(validators)
        # A copy, so a change to the caller's dict skips no class-creation check.
        self.error_messages = (
            dict(error_messages) if isinstance(error_messages, dict) else error_messages
        )
        # ``_check_transition_states`` names the field when it refuses a map of
        # the wrong shape, so a malformed map is left unnormalized here.
        self.transitions = None
        if transitions is not None and _transitions_shape_error(transitions) is None:
            # Normalizing exhausts an iterator of targets, so both the normalized
            # map and the state check read one list per source.
            transitions = {
                source: list(targets) for source, targets in transitions.items()
            }
            self.transitions = self._normalize_transitions(transitions)
        # The normalized map no longer tells a member of the field's Enum from a
        # member of another Enum with an equal value, so ``resolve_fieldspecs``
        # checks each state against this one.
        self._declared_transitions = transitions
        self._auto_generated = False
        self._annotated_auto = False
        self._from_annotation = False
        self._default_is_value = False
        self._accepts_none = None
        self._none_default = False
        # The field reader sets these for a field typed with a shared type, a
        # ``type`` statement. ``_item_spec`` holds the item's merged options.
        self.shared_type: str | None = None
        self.content_shared_type: str | None = None
        self._item_spec: FieldSpec | None = None
        # The IR names a shared type by its module and lists the field's own
        # options apart from the shared type's.
        self._shared_alias: TypeAliasType | None = None
        self._content_shared_alias: TypeAliasType | None = None
        self._own_options: Mapping[str, Any] = {}
        self.deprecated = _normalize_deprecated(deprecated)
        self.renamed_from = normalize_field_renamed_from(renamed_from)

        if self.required and (
            self.default is not _UNSET or self.default_factory is not None
        ):
            warnings.warn(
                "Field declared with required=True and an explicit default. "
                "The default will be honored; the field is effectively not required.",
                stacklevel=3,
            )

        _check_new_rules(self)
        _check_bounds(self)

    def resolve_type(self) -> Any:
        """Return the type annotation Pydantic validates the field against.

        ``choices`` become a ``Literal`` of their values. A spec built from an
        annotation is Optional when the annotation has ``| None``. For any other
        spec, a field that is not required, has no default and is not an
        identifier becomes Optional. A field declared with ``FieldSpec``, such as
        ``FieldSpec(int, default=None)``, is Optional when its default is ``None``, so
        the validated default passes.
        """
        resolved: Any = _with_item_floor(self)

        if self.choices is not None:
            resolved = Literal[_choice_values(self.choices, self.python_type)]

        # Inside ``| None``, so a field that accepts ``None`` keeps it.
        if self.conversion is not None:
            resolved = Annotated[resolved, self.conversion]

        accepts_none = self._accepts_none
        if accepts_none is None:
            accepts_none = (
                not self.required
                and self.default is _UNSET
                and self.default_factory is None
                and not self.identifier
            ) or self.default is None
        if accepts_none:
            resolved = resolved | None

        return resolved

    def resolve_field_kwargs(self) -> dict[str, Any]:
        """Return the keyword arguments for ``pydantic.Field(...)``."""
        kwargs: dict[str, Any] = {}
        json_extra: dict[str, Any] = {}

        _add_length_and_value_bounds(self, kwargs)
        _add_decimal_precision(self, kwargs, json_extra)
        _add_identifier_default(self, kwargs, json_extra)
        _add_default(self, kwargs)
        if self.description:
            kwargs["description"] = self.description

        _add_protean_metadata(self, json_extra)

        if json_extra:
            kwargs["json_schema_extra"] = json_extra

        return kwargs

    def resolve_annotated(self) -> Any:
        """Return the field as ``Annotated[type, Field(...)]``.

        The field's ``validators`` run in an ``AfterValidator``. An explicit
        ``sanitize=True`` adds a sanitizing ``AfterValidator``, and ``pattern``
        adds an ``AfterValidator`` that runs after it. A String or Text
        field that leaves ``sanitize`` unset gets one too. The domain's
        ``[field_defaults] sanitize`` setting is known only at validation time, so
        the unset field cannot decide at build time whether it sanitizes. Its
        validator returns the value untouched when that setting is off. Only an
        explicit ``sanitize=False`` gets no sanitizing validator.
        """
        return _annotated(self, self.resolve_field_kwargs())

    @staticmethod
    def _normalize_transitions(
        transitions: Mapping[Any, Iterable[Any]],
    ) -> dict[Any, list[Any]]:
        """Return the transition map with each Enum member replaced by its value.

        ``{OrderStatus.DRAFT: [OrderStatus.PLACED]}`` becomes ``{"DRAFT": ["PLACED"]}``.
        Any other state stays as written.
        """
        normalized: dict[Any, list[Any]] = {}
        for source, targets in transitions.items():
            key = source.value if isinstance(source, Enum) else source
            normalized[key] = [t.value if isinstance(t, Enum) else t for t in targets]
        return normalized

    @override
    def __repr__(self) -> str:
        factory_name = _factory_name(self)
        parts = _repr_declared_parts(self) + _repr_factory_parts(self, factory_name)
        return f"{factory_name}({', '.join(parts)})"


# A subclass could override a private name on ``FieldSpec``. The helpers below are
# module functions for that reason.
def _with_item_floor(spec: FieldSpec) -> Any:
    """Return the spec's type, with a floor of 1 on each item of a ``list[str]`` or ``set[str]``.

    Only a spec built from an annotation gets the item floor. A field typed
    with a shared item type that holds a ``field()`` call takes each item's
    type, in a ``list``, a ``set`` or a ``dict`` value, from the shared type's
    spec instead. That spec refuses an empty string unless the shared type
    sets ``min_length``. A shared item type with no ``field()`` call, such as
    ``type Sku = str``, gets the item floor in a ``list`` or a ``set``.
    """
    python_type = spec.python_type
    origin = get_origin(python_type)
    if spec._item_spec is not None and origin is not None:
        item = spec._item_spec.resolve_annotated()
        if origin is dict:
            return origin[get_args(python_type)[0], item]
        return origin[item]
    if origin is not None and _has_item_floor(spec):
        return origin[Annotated[str, MinLen(1)]]
    return python_type


def _has_item_floor(spec: FieldSpec) -> bool:
    origin = get_origin(spec.python_type)
    return (
        spec._accepts_none is not None
        and spec._item_spec is None
        and (origin is list or origin is set)
        and get_args(spec.python_type) == (str,)
    )


@dataclass(eq=False)
class _LateValueCheck:
    """Field metadata that marks a type that is or holds a string or a ``type`` statement that does not evaluate at class creation.

    ``Domain.init()`` replaces it with the check of a ``time`` or a
    ``timedelta`` when the resolved type is or holds one. ``replaced_default``
    is the plain value that replaced the default of an inherited field.
    """

    replaced_default: Any = _UNSET


@dataclass(frozen=True)
class _ItemFloor:
    """Field metadata that validates the field as ``annotation``, a type whose items have a floor."""

    annotation: Any

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return handler(self.annotation)


def _annotated(spec: FieldSpec, field_kwargs: dict[str, Any]) -> Any:
    resolved_type = spec.resolve_type()
    pydantic_field = PydanticField(**field_kwargs)

    extra_validators: list[Any] = _type_coercion_validators(spec)

    sanitize_validator = _sanitize_after_validator(spec)
    if sanitize_validator is not None:
        extra_validators.append(sanitize_validator)

    if spec.pattern is not None and _holds_text(spec):
        extra_validators.append(
            AfterValidator(_make_pattern_check(PatternValidator(spec.pattern)))
        )

    if spec.validators:
        extra_validators.append(
            AfterValidator(_make_protean_validators_runner(list(spec.validators)))
        )

    # Pydantic runs the last before-validator of an annotation first, so no other
    # check in the annotation sees a dict given in place of a value object. A
    # class's own ``@field_validator`` in ``before`` or ``wrap`` mode still runs first.
    if holds_value_object(resolved_type) or _holds_string(resolved_type):
        extra_validators.append(_RefusesDict())

    if extra_validators:
        return Annotated[
            resolved_type,
            pydantic_field,
            *extra_validators,
        ]
    return Annotated[resolved_type, pydantic_field]


def _check_one_default(default: Any, default_factory: Any) -> None:
    if default is not _UNSET and default_factory is not None:
        raise IncorrectUsageError(
            "A field declares one of `default` and `default_factory`, and this "
            "one declares both. Pass `default` for a value, or `default_factory` "
            "for a function of no arguments that returns the value."
        )
    if default_factory is not None and not callable(default_factory):
        raise IncorrectUsageError(
            f"`default_factory` takes a function of no arguments, and this field "
            f"passes {default_factory!r}. Pass the value as `default`."
        )


def _check_factory_signature(default_factory: Callable[..., Any]) -> None:
    try:
        signature = inspect.signature(default_factory)
    except (TypeError, ValueError):
        # A builtin such as ``dict`` has no readable signature.
        return
    for parameter in signature.parameters.values():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        if parameter.default is parameter.empty:
            raise IncorrectUsageError(
                f"`default_factory` takes a function of no arguments, and "
                f"`{_callable_name(default_factory)}` requires the parameter "
                f"`{parameter.name}`. Give `{parameter.name}` a default, or pass "
                f"a function that takes no arguments."
            )


def _callable_name(fn: Callable[..., Any]) -> str:
    return getattr(fn, "__name__", repr(fn))


_BOUND_NAMES = ("min_value", "max_value", "greater_than", "less_than")


def _bounded_type(spec: FieldSpec) -> Any:
    """Return the type a value bound limits: the serializer's return type on a converted field."""
    return spec.conversion.stored_type if spec.conversion else spec.python_type


def _check_new_rules(spec: FieldSpec) -> None:
    """Raise when ``greater_than``, ``less_than`` or ``pattern`` does not fit the spec.

    Raises:
        IncorrectUsageError: An exclusive bound is set on a type other than
            ``int``, ``float`` or ``Decimal``, it shares a side with
            ``min_value`` or ``max_value``, or ``pattern`` is set on a field
            other than a ``str`` of kind ``standard``, is not a string or does
            not compile.
    """
    declarer = _declarer(spec)
    for exclusive in ("greater_than", "less_than"):
        if getattr(spec, exclusive) is not None and not any(
            _bounded_type(spec) is tp for tp in _NUMERIC_TYPES
        ):
            raise IncorrectUsageError(
                f"{declarer} declares `{exclusive}`, which fits only `int`, "
                f"`float` and `Decimal`."
            )
    for inclusive, exclusive in _ONE_SIDE_BOUNDS:
        if (
            getattr(spec, inclusive) is not None
            and getattr(spec, exclusive) is not None
        ):
            raise IncorrectUsageError(
                f"{declarer} declares both `{inclusive}` and `{exclusive}`, which "
                f"bound the same side of the value. Keep one."
            )
    if spec.pattern is None:
        return
    if spec.python_type is not str or spec.field_kind != "standard":
        raise IncorrectUsageError(
            f"{declarer} declares `pattern`, which fits only a `str` of kind "
            f"`standard`."
        )
    _check_pattern(declarer, spec.pattern)


def _declarer(spec: FieldSpec) -> str:
    """Return the ``FieldSpec`` call that an error message names, with its type and kind."""
    kind = "" if spec.field_kind == "standard" else f", field_kind={spec.field_kind!r}"
    return f"`FieldSpec({_type_name(spec.python_type)}{kind})`"


def _check_bounds(spec: FieldSpec) -> None:
    """Raise ``ValidationError`` keyed on a bound the IR cannot write as JSON."""
    if all(getattr(spec, name) is None for name in _BOUND_NAMES):
        return
    python_type = _bounded_type(spec)
    if spec.choices is not None:
        python_type = Literal[_choice_values(spec.choices, spec.python_type)]
    ir_type = ir_mapping.resolve_type_name(
        ir_mapping.unwrap_type(python_type), spec.field_kind
    )
    for name in _BOUND_NAMES:
        bound = getattr(spec, name)
        if bound is not None:
            problem = ir_mapping.bound_problem(bound, ir_type)
            if problem is not None:
                raise ProteanValidationError({name: [problem]})


def _choice_values(
    choices: type[Enum] | Iterable[Any], python_type: Any
) -> tuple[Any, ...]:
    if isinstance(choices, type) and issubclass(choices, Enum):
        values = tuple(item.value for item in choices)
        # An Enum class cannot be rewritten at declaration, so its datetime
        # values become UTC-aware here.
        if python_type is _dt.datetime:
            return tuple(_utc_datetime(value) for value in values)
        return values
    return tuple(choices)


def _utc_datetime_choices(python_type: Any, choices: Any) -> Any:
    """Return a datetime field's choices with each choice UTC-aware.

    A naive choice is read as UTC. A list, tuple or set keeps its type, and any
    other iterable, such as a dict or a generator, becomes a tuple of its items.
    An ``Enum`` class, and the choices of any other field, are returned
    unchanged.
    """
    if (
        python_type is not _dt.datetime
        or choices is None
        or (isinstance(choices, type) and issubclass(choices, Enum))
    ):
        return choices
    if isinstance(choices, (list, tuple, set, frozenset)):
        return type(choices)(_utc_datetime(choice) for choice in choices)
    return tuple(_utc_datetime(choice) for choice in choices)


_DATETIME_ADAPTER: TypeAdapter[_dt.datetime] = TypeAdapter(_dt.datetime)


def _parse_utc_datetime(v: Any) -> Any:
    """Return a string or datetime as a UTC-aware datetime, before the type check.

    A ``choices`` field checks the value against a ``Literal`` of UTC-aware
    datetimes, so a string and a naive or offset datetime must become UTC-aware
    first. A string that does not parse is returned unchanged, and the type
    check reports it.
    """
    return _utc_datetime(_parse_datetime(v))


def _parse_datetime(v: Any) -> Any:
    """Return the datetime that a string spells, with its offset or lack of one.

    Any other value, and a string that does not parse, is returned unchanged.
    """
    # Pydantic refuses a UTC offset with seconds in text, and ``isoformat()``
    # writes one.
    return _read_text(_DATETIME_ADAPTER, _read_isoformat(v))


def _parse_utc_datetime_each(v: Any) -> Any:
    """Apply :func:`_parse_utc_datetime` to each item of a list, nested or not.

    Every iterable Pydantic accepts as a list is parsed, including a tuple, a
    set, a deque and a generator, and is returned as a list. Any other value is
    returned unchanged.
    """
    if not _is_list_input(v):
        return v
    return [
        _parse_utc_datetime_each(item)
        if _is_list_input(item)
        else _parse_utc_datetime(item)
        for item in v
    ]


def _is_list_input(v: Any) -> bool:
    return isinstance(v, Iterable) and not isinstance(
        v, (str, bytes, bytearray, Mapping)
    )


def _is_plain_str(python_type: Any) -> bool:
    """Return whether the type is ``str`` or a subclass that is not an ``Enum``.

    A ``StrEnum`` member must keep its type and match a member exactly, so it
    takes no length bound and no sanitizer.
    """
    return (
        isinstance(python_type, type)
        and issubclass(python_type, str)
        and not issubclass(python_type, Enum)
    )


def _holds_text(spec: FieldSpec) -> bool:
    """Return whether the length, pattern and sanitize rules of a string apply to the field.

    They do not apply to a class with a converter, even one that subclasses ``str``.
    """
    return spec.conversion is None and _is_plain_str(spec.python_type)


def _is_collection_type(python_type: Any) -> bool:
    """Return whether the type is a ``list``, a ``set``, a ``dict``, or a union of lists and dicts.

    The union covers the free-form JSON type ``dict[str, Any] | list[Any]`` and
    the ``dict | list`` of a ``FieldSpec(dict | list)``.
    """
    origin = get_origin(python_type)
    if origin is types.UnionType or origin is Union:
        return all(
            _is_one_of(get_origin(arm) or arm, (list, dict))
            for arm in get_args(python_type)
        )
    return _is_one_of(origin or python_type, (list, set, dict))


def _is_one_of(tp: Any, choices: tuple[type, ...]) -> bool:
    # ``is``, not ``in``: ``in`` calls ``__eq__``, which an annotation object
    # may define to raise.
    return any(tp is choice for choice in choices)


def _add_length_bounds(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    # Pydantic counts the characters of a string, the items of a list or set
    # and the keys of a dict.
    is_str = _holds_text(spec)
    if not (is_str or _is_collection_type(spec.python_type)):
        return
    if spec.max_length is not None:
        kwargs["max_length"] = spec.max_length
    min_length = _effective_min_length(spec)
    if min_length is not None:
        kwargs["min_length"] = min_length


def _effective_min_length(spec: FieldSpec) -> int | None:
    """Return the fewest characters or items the field allows, or ``None`` for no floor.

    An explicit ``min_length`` wins. A ``str`` built from an annotation with no
    ``| None`` has a floor of 1, and so does a list, set or dict built from an
    annotation with no default. A field such as ``FieldSpec(str)`` has a
    floor of 1 only on a required string.
    """
    if spec.min_length is not None:
        return spec.min_length
    is_str = _holds_text(spec)
    if spec._accepts_none is None:
        return 1 if is_str and spec.required else None
    if is_str:
        return None if spec._accepts_none else 1
    if _is_collection_type(spec.python_type) and spec.required:
        return 1
    return None


def _add_length_and_value_bounds(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    _add_length_bounds(spec, kwargs)
    if spec.conversion is not None:
        # The conversion checks its bounds on the serialized value.
        return
    if spec.max_value is not None:
        kwargs["le"] = spec.max_value
    if spec.min_value is not None:
        kwargs["ge"] = spec.min_value
    if spec.less_than is not None:
        kwargs["lt"] = spec.less_than
    if spec.greater_than is not None:
        kwargs["gt"] = spec.greater_than


def _add_decimal_precision(
    spec: FieldSpec, kwargs: dict[str, Any], json_extra: dict[str, Any]
) -> None:
    # ``ResolvedField`` reads precision and scale back from ``json_extra`` for the
    # SQLAlchemy ``NUMERIC(p, s)`` mapping.
    if _bare_type(spec.python_type) is not decimal.Decimal:
        return
    if spec.precision is not None:
        kwargs["max_digits"] = spec.precision
        json_extra["precision"] = spec.precision
    if spec.scale is not None:
        kwargs["decimal_places"] = spec.scale
        json_extra["scale"] = spec.scale


def _set_identity_default(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    if spec._annotated_auto and spec.python_type is str:
        # An ``auto`` field annotated ``str`` holds the text of a ``uuid`` identity.
        kwargs["default_factory"] = lambda: (
            str(v) if isinstance(v := _generate_identity(), UUID) else v
        )
    else:
        kwargs["default_factory"] = lambda: _generate_identity()
    # Validation checks the generated value against the annotation. On a
    # ``FieldSpec``, it also lets ``_coerce_to_str`` turn the value into a string.
    kwargs["validate_default"] = True


def _add_identifier_default(
    spec: FieldSpec, kwargs: dict[str, Any], json_extra: dict[str, Any]
) -> None:
    if not spec.identifier:
        return
    json_extra["identifier"] = True
    if spec.default is not _UNSET or spec.default_factory is not None:
        return
    if spec.field_kind in ("identifier", "auto"):
        _set_identity_default(spec, kwargs)
        json_extra["_generated_identity"] = True


def _add_default(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    if spec.time_role is not None:
        # The constructor fills the field. On an event-sourced aggregate it
        # does not, and the field starts unset. An unvalidated ``None`` default
        # gives that state while a passed ``None`` still fails.
        kwargs["default"] = None
        kwargs["validate_default"] = False
        return
    if (
        not spec.identifier
        and spec.field_kind == "auto"
        and spec.default is _UNSET
        and spec.default_factory is None
    ):
        _set_identity_default(spec, kwargs)

    if spec.default_factory is not None:
        kwargs["default_factory"] = spec.default_factory
    elif spec.default is not _UNSET:
        if callable(spec.default) and not spec._default_is_value:
            kwargs["default_factory"] = spec.default
        elif isinstance(spec.default, (list, dict)) and spec._default_is_value:
            # The value of a mixin can hold a mutable object, such as a tuple of
            # lists, that a shallow copy shares between instances.
            kwargs["default_factory"] = lambda d=spec.default: copy.deepcopy(d)
        elif isinstance(spec.default, (list, dict)):
            # Each instance gets its own copy of a mutable default.
            kwargs["default_factory"] = lambda d=spec.default: type(d)(d)
        else:
            kwargs["default"] = spec.default
    elif not spec.required and not spec.identifier and "default_factory" not in kwargs:
        kwargs["default"] = None


def _add_protean_flags(spec: FieldSpec, json_extra: dict[str, Any]) -> None:
    if spec.unique:
        json_extra["unique"] = True
    # The IR records only an explicit ``sanitize=True``. An unset field sanitizes
    # by the domain setting at validation time. The field declares nothing about it.
    if spec.sanitize is True:
        json_extra["sanitize"] = True
    if spec._auto_generated:
        json_extra["_auto_generated"] = True
    if spec._annotated_auto:
        json_extra["_annotated_auto"] = True
    if spec._from_annotation:
        json_extra["_from_annotation"] = True
    if spec.frozen:
        json_extra["_frozen"] = True


def _add_protean_metadata(spec: FieldSpec, json_extra: dict[str, Any]) -> None:
    _add_protean_flags(spec, json_extra)
    if spec.field_kind != "standard":
        json_extra["field_kind"] = spec.field_kind
    if spec.validators:
        json_extra["_validators"] = list(spec.validators)
    if spec.error_messages:
        json_extra["_error_messages"] = spec.error_messages
    if spec.transitions is not None:
        json_extra["transitions"] = spec.transitions
    if spec.deprecated is not None:
        json_extra["_deprecated"] = spec.deprecated
    if spec.renamed_from is not None:
        json_extra["_renamed_from"] = spec.renamed_from
    # ``ResolvedField`` reads the pattern back for the IR. The key is
    # ``_pattern``, so ``model_json_schema()`` publishes no ``pattern``
    # keyword, which a JSON Schema reader matches anywhere in the value.
    if spec.pattern is not None and _holds_text(spec):
        json_extra["_pattern"] = spec.pattern


def _type_coercion_validators(spec: FieldSpec) -> list[Any]:
    validators: list[Any] = []

    # Pydantic's strict mode rejects an int or a UUID for a string identity.
    # ``_coerce_to_str`` turns the value into a string first. The ``field_kind`` check
    # also covers a field of kind ``identifier`` that is a reference.
    # An annotation-driven ``auto`` field validates the value without this coercion.
    if (
        spec.python_type is str
        and not spec._annotated_auto
        and (spec.identifier or spec.field_kind in ("identifier", "auto"))
    ):
        validators.append(BeforeValidator(_coerce_to_str))

    validators.extend(_datetime_validators(spec))
    validators.extend(_stored_choice_validators(spec))
    validators.extend(_item_choice_validators(spec))

    # ``bytes`` has one text form, base64, so a string never reads as UTF-8.
    if base64_reader := _base64_reader(spec.python_type):
        validators.append(BeforeValidator(base64_reader))

    validators.extend(_time_and_timedelta_validators(spec))

    # Before, not after: Pydantic's lax mode has already turned a bool into
    # ``1`` or ``1.0`` by the time an after-validator sees it.
    if spec.python_type is int or spec.python_type is float:
        validators.append(BeforeValidator(_reject_bool))
    elif depth := _numeric_list_depth(spec.python_type):
        # The validator goes on the list, because adapters and the IR read the
        # element type.
        validators.append(
            BeforeValidator(functools.partial(_reject_bool_each, depth=depth))
        )

    # A ``FieldSpec(dict | list)`` holds free-form JSON, and so does each item of a
    # list whose ``content_type`` is one. Before, not after:
    # Pydantic's lax mode turns a top-level set or tuple into a list.
    if spec.python_type == dict | list:
        validators.append(BeforeValidator(_require_json_content))
    elif depth := _untyped_dict_list_depth(spec):
        validators.append(
            BeforeValidator(functools.partial(_require_json_content_each, depth=depth))
        )
    elif spec._accepts_none is not None and (
        json_check := _free_form_json_validator(spec.python_type)
    ):
        # Only a spec built from an annotation sets ``_accepts_none``. A declared
        # ``FieldSpec(list[Any])`` leaves it unset and keeps its unchecked content.
        validators.append(json_check)

    return validators


def _time_and_timedelta_validators(spec: FieldSpec) -> list[Any]:
    # Before, not after: a ``choices`` field's ``Literal`` check returns the
    # naive choice for a value in a named zone, because Python compares the two
    # as equal.
    read = _naive_time_reader(spec.python_type) or _timedelta_reader(spec.python_type)
    if read is not None:
        return [BeforeValidator(read)]
    if _holds_string(spec.python_type) or _holds_unresolved_alias(spec.python_type):
        return [_LateValueCheck()]
    return []


def _datetime_validators(spec: FieldSpec) -> list[Any]:
    validators: list[Any] = []
    # A datetime value is held UTC-aware, a naive one read as UTC. The
    # before-validator parses a string and runs ahead of a ``choices`` field's
    # ``Literal`` check. On a field without choices, the after-validator
    # converts a value Pydantic parses itself, such as a timestamp. Class
    # creation refuses a choice that is not a datetime. A spec resolved outside
    # a class keeps such choices, such as ISO strings, and gets no parse, so a
    # string value still matches them.
    if spec.python_type is _dt.datetime:
        if spec.choices is None or all(
            isinstance(choice, _dt.datetime)
            for choice in _choice_values(spec.choices, spec.python_type)
        ):
            validators.append(BeforeValidator(_parse_utc_datetime))
        validators.append(AfterValidator(_utc_datetime))
    elif _is_datetime_list(spec.python_type):
        # The validators go on the list, because adapters and the IR read the
        # element type and expect a plain ``datetime``.
        validators.append(BeforeValidator(_parse_utc_datetime_each))
        validators.append(AfterValidator(_utc_datetime_each))
    elif (parse := _datetime_reader(spec.python_type, _parse_utc_datetime)) and (
        convert := _datetime_reader(spec.python_type, _utc_datetime)
    ):
        # A ``set``, a ``dict``, a ``list[datetime | None]``, or a list field of these.
        if _is_set_type(spec.python_type):
            validators.append(BeforeValidator(_merge_equal_instants))
        validators.append(BeforeValidator(parse))
        validators.append(AfterValidator(convert))
    return validators


def _is_set_type(python_type: Any) -> bool:
    return get_origin(_split_optional(python_type)[0]) is set


def _merge_equal_instants(v: Any, info: ValidationInfo) -> Any:
    # Pydantic counts a set's items before the after-validator converts them to
    # UTC. It reads a ``date`` or ``bytes`` as a naive datetime, which would
    # count apart from the same instant in UTC.
    if _is_strict(info):
        return v
    return _read_set(_validated_utc_datetime, v)


def _validated_utc_datetime(v: Any) -> Any:
    """Return the UTC-aware datetime Pydantic reads from ``v``, or ``v`` when it reads none."""
    try:
        return _utc_datetime(_DATETIME_ADAPTER.validate_python(v))
    except PydanticValidationError:
        return v


def _sanitize_after_validator(spec: FieldSpec) -> AfterValidator | None:
    # Sanitizing skips a ``choices`` field. Its value must match a declared choice
    # exactly. HTML escaping would break the match. See ADR-0026.
    # An explicit ``sanitize=False`` gets no validator. The raw field then checks
    # length on its raw input and runs no sanitizer on any value.
    sanitize_applies = spec.sanitize is True or (
        spec.sanitize is None and spec.field_kind in ("standard", "text")
    )
    if not (sanitize_applies and spec.choices is None and _holds_text(spec)):
        return None

    return AfterValidator(
        _Sanitizer(
            _effective_min_length(spec),
            spec.max_length,
            always=spec.sanitize is True,
        )
    )


def _make_protean_validators_runner(
    validators: list[Callable[..., Any]],
) -> Callable[[Any], Any]:
    def _run_protean_validators(v: Any) -> Any:
        # An optional field left unset arrives as ``None`` and must not be
        # validated, as in the descriptor field system.
        if v in EMPTY_VALUES:
            return v
        for validator_fn in validators:
            try:
                validator_fn(v)
            except ProteanValidationError as e:
                # Pydantic maps a ``ValueError`` to the field name, which the
                # converter needs to key the messages.
                messages = getattr(validator_fn, "error", e.messages)
                raise _FieldValidatorError(messages, e.codes) from e
            except (PydanticCustomError, PydanticKnownError) as e:
                raise PydanticCustomError(
                    e.type,
                    e.message_template,
                    {**(e.context or {}), _CALLABLE_MARK: True},
                ) from e
            except ValueError as e:
                raise _CallableValueError(str(e)) from e
            except AssertionError as e:
                raise _CallableAssertionError(str(e)) from e
        return v

    return _run_protean_validators


# Pydantic gives a validator's ``ValueError`` and ``AssertionError`` the same
# error types as Protean's own checks raise. These subclasses mark a failure
# from a ``validators`` callable, which keeps its own text.
class _CallableValueError(ValueError):
    pass


class _CallableAssertionError(AssertionError):
    pass


# The ``ctx`` key that marks a Pydantic error raised by a ``validators`` callable.
_CALLABLE_MARK = "protean_validators_callable"


class _PatternMismatch(_FieldValidatorError):
    """A ``pattern`` failure, which takes the field's ``pattern`` text."""


def _make_pattern_check(validator: PatternValidator) -> Callable[[Any], Any]:
    def _match_pattern(v: Any) -> Any:
        # An empty string is checked like any other value. Only ``None`` skips.
        if v is None:
            return v
        try:
            validator(v)
        except ProteanValidationError as e:
            raise _PatternMismatch(e.messages, e.codes) from e
        return v

    return _match_pattern


_FACTORY_NAMES: dict[tuple[type, str], str] = {
    (str, "standard"): "String",
    (str, "text"): "Text",
    (str, "identifier"): "Identifier",
    (str, "status"): "Status",
    (str, "auto"): "Auto",
    (int, "auto"): "Auto",
    (int, "standard"): "Integer",
    (float, "standard"): "Float",
    (decimal.Decimal, "standard"): "Decimal",
    (bool, "standard"): "Boolean",
}


def _factory_name(spec: FieldSpec) -> str:
    base_type = spec.python_type
    origin = getattr(base_type, "__origin__", None)
    if origin is list:
        return "List"
    if origin is dict or base_type is dict:
        return "Dict"
    if base_type is _dt.date:
        return "Date"
    if base_type is _dt.datetime:
        return "DateTime"
    return _FACTORY_NAMES.get((base_type, spec.field_kind), "FieldSpec")


def _repr_declared_parts(spec: FieldSpec) -> list[str]:
    parts: list[str] = []
    if spec.description:
        parts.append(f"description={spec.description!r}")
    if spec.identifier:
        parts.append("identifier=True")
    if not spec.identifier and spec.required:
        parts.append("required=True")
    if spec.default is not _UNSET:
        if callable(spec.default) and not spec._default_is_value:
            parts.append(f"default={_callable_name(spec.default)}")
        else:
            parts.append(f"default={spec.default!r}")
    if spec.default_factory is not None:
        parts.append(f"default_factory={_callable_name(spec.default_factory)}")
    return parts + _repr_limit_parts(spec)


_REPR_LIMIT_NAMES = (
    "max_length",
    "min_length",
    "max_value",
    "min_value",
    "less_than",
    "greater_than",
)


def _repr_limit_parts(spec: FieldSpec) -> list[str]:
    parts = [
        f"{name}={getattr(spec, name)}"
        for name in _REPR_LIMIT_NAMES
        if getattr(spec, name) is not None
    ]
    if spec.pattern is not None:
        parts.append(f"pattern={spec.pattern!r}")
    return parts


def _repr_factory_parts(spec: FieldSpec, factory_name: str) -> list[str]:
    parts: list[str] = []
    # Both explicit values differ from the unset default. Under
    # ``[field_defaults] sanitize = true`` an unset field cleans and an explicit
    # ``sanitize=False`` stays raw, so the repr shows both.
    if factory_name in ("String", "Text") and spec.sanitize is not None:
        parts.append(f"sanitize={spec.sanitize}")
    if factory_name == "Status" and spec.transitions is not None:
        n_rules = sum(len(v) for v in spec.transitions.values())
        parts.append(f"transitions=<{n_rules} rules>")
    return parts


@final
class _FieldDeclaration(MixinDeclaration):
    """Hold the arguments of a ``field()`` or ``auto()`` call until its class is built.

    ``options`` holds the ``FieldSpec`` options the call sets, by keyword.
    ``passed`` holds every keyword the call passed, one at its default value
    included. ``copies_default`` allows a mutable default, which each instance
    copies.
    """

    __slots__ = (
        "_auto",
        "copies_default",
        "default",
        "default_factory",
        "options",
        "passed",
    )

    def __init__(
        self,
        default: Any,
        default_factory: Callable[[], Any] | None,
        options: Mapping[str, Any] | None = None,
    ) -> None:
        self.default = default
        self.default_factory = default_factory
        self.options: dict[str, Any] = dict(options or {})
        self.passed: frozenset[str] = frozenset()
        self.copies_default = False
        self._auto = False

    def __get__(self, instance: Any, owner: type | None = None) -> Self:
        """Raise ``AttributeError``, or return the declaration on a Pydantic model outside Protean.

        Pydantic reads defaults with ``getattr``, so it sees a declaration on
        an element or a plain mixin as no default.
        """
        if (
            owner is not None
            and issubclass(owner, BaseModel)
            and not issubclass(owner, Element)
        ):
            return self
        raise AttributeError("A field declaration has no value on its class.")

    def with_default(self, default: Any) -> "_FieldDeclaration":
        """Return a copy that has ``default`` in place of its own default or default factory.

        ``...`` removes the default, as it does in ``name: str = ...``.
        """
        copied = _FieldDeclaration(
            _UNSET if default is Ellipsis else default, None, self.options
        )
        copied.passed = self.passed
        copied._auto = self._auto
        return copied

    def __get_pydantic_core_schema__(self, source: Any, handler: Any) -> Any:
        """Raise when a declaration reaches Pydantic inside ``Annotated[...]``.

        Raises:
            IncorrectUsageError: Pydantic builds a type whose ``Annotated[...]``
                holds this ``field()`` or ``auto()``, such as a shared type
                declared after the class that uses it under deferred annotations.
        """
        raise _late_options_error(source, self)

    @override
    def __repr__(self) -> str:
        parts: list[str] = []
        if self.default is not _UNSET:
            parts.append(f"default={self.default!r}")
        if self.default_factory is not None:
            parts.append(f"default_factory={_callable_name(self.default_factory)}")
        for keyword, value in self.options.items():
            if keyword == "validators":
                names = ", ".join(_callable_name(fn) for fn in value)
                parts.append(f"validators=[{names}]")
            elif keyword in _CONVERSION_KEYWORDS:
                parts.append(f"{keyword}={callable_name(value)}")
            elif keyword == "time_role":
                parts.insert(0, f"on={value!r}")
            else:
                parts.append(f"{keyword}={value!r}")
        if self._auto:
            factory = "auto"
        elif "time_role" in self.options:
            factory = "timestamp"
        else:
            factory = "field"
        return f"{factory}({', '.join(parts)})"


def _late_options_error(
    source: Any, declaration: _FieldDeclaration
) -> IncorrectUsageError:
    """Return the error for a ``field()`` or ``auto()`` in ``Annotated[source, ...]`` that class creation did not read."""
    written = f"`Annotated[{_type_name(source)}, {declaration!r}]`"
    if declaration._auto:
        return IncorrectUsageError(
            f"{written} holds `auto()`. Declare `auto()` on the field, not "
            "inside `Annotated[...]`."
        )
    return IncorrectUsageError(
        f"{written} reached Pydantic without its `field()` options. Declare "
        "each shared type before the class that uses it."
    )


class ErrorMessages(TypedDict, total=False):
    """The texts a field may set, keyed by the check that each one replaces."""

    required: str
    type: str
    max_length: str
    min_length: str
    min_value: str
    max_value: str
    greater_than: str
    less_than: str
    precision: str
    scale: str
    pattern: str
    choices: str
    unique: str
    frozen: str
    transitions: str


def _records_passed_keywords[**P](
    declare: Callable[P, _FieldDeclaration],
) -> Callable[P, Any]:
    """Return ``declare`` with each declaration it returns holding the keywords passed to it."""

    @functools.wraps(declare)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
        declaration = declare(*args, **kwargs)
        declaration.passed = frozenset(kwargs)
        return declaration

    return wrapper


# The declared annotation fixes ``T``, so a type checker reports a state of
# another type in the map. No other overload takes ``transitions``: a checker
# that finds no match for the typed map would fall through to it in silence.
@overload
def field[T](
    *,
    default: Any = _UNSET,
    default_factory: Callable[[], Any] | None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
    transitions: Mapping[T, Sequence[T]] | None,
) -> T: ...  # pragma: no cover


@overload
def field[T](
    *,
    default: T,
    default_factory: None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
) -> T: ...  # pragma: no cover


@overload
def field[T](
    *,
    default_factory: Callable[[], T],
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
) -> T: ...  # pragma: no cover


@overload
def field[T](
    *,
    default_factory: None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[T],
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
) -> T: ...  # pragma: no cover


# ``choices: None`` keeps a mismatched ``choices`` list from matching here, where
# the ``Any`` result would hide the error.
@overload
def field(
    *,
    default_factory: None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
) -> Any: ...  # pragma: no cover


# A shared type refuses an option passed at its default value, which
# ``options`` leaves out.
@_records_passed_keywords
def field(
    *,
    default: Any = _UNSET,
    default_factory: Callable[[], Any] | None = None,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    transitions: Mapping[Any, Sequence[Any]] | None = None,
    via: str | None = None,
    converter: Callable[[Any], Any] | None = None,
    serializer: Callable[[Any], Any] | None = None,
    **unknown: Any,
) -> _FieldDeclaration:
    """Declare the rules of a field whose annotation states its type.

    ``name: str = field()`` declares a required ``name``. The class that holds the
    declaration builds a ``FieldSpec`` from the annotation and these arguments.
    A field with no ``default`` and no ``default_factory`` is required, also when
    its annotation accepts ``None``. With ``init=False``, a field whose
    annotation accepts ``None`` is optional. With no default, it starts as ``None``.

    Each rule keyword fits some annotated types, checked after ``| None`` is
    removed. ``max_length`` and ``min_length`` fit ``str``, ``list``, ``set``,
    ``dict`` and a union of ``list`` and ``dict`` types, such as
    ``dict[str, Any] | list[Any]``. ``pattern`` and ``sanitize`` fit ``str``.
    ``min_value``, ``max_value``, ``greater_than`` and ``less_than`` fit
    ``int``, ``float`` and ``Decimal``. ``precision`` and ``scale`` fit
    ``Decimal``. Protean compares the type exactly for these keywords.
    ``choices`` fits one type, and refuses the collection types that
    ``max_length`` fits, any other union, ``Any``, a ``Literal`` and a
    ``NewType``. ``transitions`` fits any Enum class. ``via`` fits only a
    child entity field. A child entity field takes ``validators``, ``frozen``,
    ``init``, ``error_messages``, ``description``, ``deprecated``,
    ``renamed_from`` and ``via``, and a child list also takes ``min_length``
    and ``max_length``. ``converter`` and ``serializer`` fit only a class
    outside the legal field types, and such a class needs both. The value
    bounds of that field fit the type its serializer returns. The other
    keywords fit any other type.
    So ``bool`` takes no value bound, and an Enum takes no length bound.

    Args:
        default: The field's value when the caller passes none. It is never
            called. The class that holds the field refuses a list, dict or set,
            a function or class, and a value the field's type rejects. The
            type check waits for instance build when the annotation does not
            resolve, when a ``before``, ``wrap`` or ``plain`` validator
            receives the field, and when the default cannot be deep-copied.
        default_factory: A function of no arguments. Each instance that gets no
            value gets the function's return value. The function is never
            called at class creation.
        max_length: The most characters a string allows, the most items a list
            or set holds, or the most keys a dict holds. On
            ``dict[str, Any] | list[Any]``, it counts the keys of a dict value
            and the items of a list value.
        min_length: The fewest characters a string allows, the fewest items a
            list or set holds, or the fewest keys a dict holds. With no
            ``min_length``, a ``str`` with no ``| None`` refuses ``""``, and a
            list, set or dict with no default refuses an empty value.
        min_value: The lowest value allowed.
        max_value: The highest value allowed.
        greater_than: A value the field's value must be greater than.
        less_than: A value the field's value must be less than.
        precision: The total number of digits of a ``Decimal``. It needs a
            ``scale``.
        scale: The number of digits after the decimal point of a ``Decimal``.
            It needs a ``precision``.
        pattern: A regular expression, as a string, that the whole value must
            match. The check runs after ``sanitize``. A ``None`` value skips it,
            and an empty string is checked. A value that does not match raises
            ``ValidationError`` with ``String should match pattern '<pattern>'``.
        choices: A non-empty list of the values the field accepts. The type of
            each value is exactly the annotated type, with ``None`` removed, so
            ``True`` does not fit ``int`` and ``1`` does not fit ``float``. For
            an Enum vocabulary, annotate the field with the Enum class.
        unique: Whether the value must be unique in the repository.
        identifier: Whether the field is the element's identity. The element
            then gets no added ``id`` field. The annotation is exactly
            ``str``, ``int`` or ``uuid.UUID`` and does not accept ``None``,
            and the field takes no ``default``. With no ``default_factory``,
            the caller gives the value.
        sanitize: Whether to clean HTML markup in the value: tags outside the
            allowed list are escaped. Left unset, the domain's
            ``[field_defaults] sanitize`` setting decides.
        validators: Callables that check the value. A validator fails by raising
            ``ValidationError`` or ``ValueError``.
        description: A description of the field.
        deprecated: Marks the field as deprecated. Either a version string, or a
            dict with a ``since`` key and an optional ``removal`` key.
        renamed_from: An old name, or a list of old names, for the field.
        init: ``False`` marks a field that the class's own methods set. Such
            a field needs a ``default``, a ``default_factory`` or an
            annotation that accepts ``None``, which then gives a new instance
            ``None``. A frozen ``init=False`` field needs a ``default`` or a
            ``default_factory``, see ``frozen``.
        frozen: ``True`` refuses every assignment to the field after the
            element is built, the value it already holds included, with a
            ``ValidationError`` keyed by the field name. The constructor, a
            repository load and an ``@apply`` handler of the element's own
            aggregate set the field.
        error_messages: Texts that replace the default message of a check,
            keyed by the name of the argument that declares it:
            ``max_length``, ``min_length``, ``min_value``, ``max_value``,
            ``greater_than``, ``less_than``, ``precision``, ``scale``,
            ``pattern``, ``choices``, ``unique``, ``frozen`` or
            ``transitions``. ``unique`` also fits an identifier. ``required``
            covers a missing value and ``None``. It also covers an empty value
            the field refuses with no declared ``min_length``, and an empty
            item of a ``list[str]`` or ``set[str]`` whatever its bounds.
            ``type`` covers every other failure on the value, an item of a
            list or set included. A ``validators`` failure keeps its own text.
            A text may name its own key in braces, as in ``"Order at least
            {min_value}"``, which writes the declared value. ``{{`` and ``}}``
            write a literal brace. Texts under ``required``, ``type``,
            ``unique`` and ``frozen`` take no placeholder. A check with no
            text keeps its default message.
        transitions: For an Enum field: a map from each state to the states it
            may change to, each named as a member of the Enum. An assignment
            the map does not allow raises ``ValidationError``. A state that is
            not a key in the map is terminal, so an empty map makes every state
            terminal. A field with no value takes any first state. An aggregate,
            an entity, a projection and a process manager enforce the map.
        via: For a child entity field: the name of the child's attribute
            that holds the parent's identifier, in place of ``<parent>_id``.
        converter: For a class outside the legal field types: a function that
            takes a passed or stored value and returns an instance of the
            class. Protean calls it only with a value that is neither an
            instance of the class nor ``None``. Its ``ValueError``, and a
            result of another type, raise ``ValidationError`` under the
            field's name.
        serializer: For a class outside the legal field types: a function that
            takes an instance and returns the value Protean stores, publishes
            and filters by. Its return annotation names the stored type: a
            scalar type, or a free-form JSON ``dict`` or ``list``. ``min_value``,
            ``max_value``, ``greater_than`` and ``less_than`` limit its result.
        **unknown: Refused. It holds each keyword outside this list.

    Raises:
        IncorrectUsageError: Both ``default`` and ``default_factory`` are passed,
            ``default_factory`` is not callable, or ``default_factory`` has a
            positional or keyword-only parameter with no default. When the
            class is created, or in ``Domain.init()`` for an annotation quoted
            as a whole that does not resolve before then: a rule keyword does
            not fit the annotated type, a bound is a ``bool``, ``min_value``
            and ``greater_than`` are both set, ``max_value`` and ``less_than``
            are both set, ``pattern`` is not a string, not a valid regular
            expression or opens with a global flag such as ``(?i)``,
            ``max_length`` or ``min_length`` is not an ``int`` of zero or more,
            ``min_length`` is above ``max_length``, only one of ``precision``
            and ``scale`` is set, or ``choices`` is not a non-empty list, is
            set on a ``list``, ``set`` or ``dict`` field, a union, ``Any``, a
            ``Literal`` or a ``NewType``, or holds a value of another type than
            the annotated type. ``transitions`` is set and the annotation is not
            an Enum class, alone or with ``| None``, the map is not a mapping
            from each state to a list of states, or a state in the map is not
            a member of that Enum. ``transitions`` is set on a value object, a
            command, an event or a query. ``init`` is ``False`` and the field
            has no ``default``, no ``default_factory`` and no ``| None``.
            ``frozen=True`` is set on a value object, a command, an event or
            a query. ``frozen`` is ``True``, ``init`` is ``False`` and the
            field has no ``default`` and no ``default_factory``.
            ``error_messages`` is not a dict of texts, holds a key for a check
            the field does not declare, or holds a text with a placeholder
            other than its own key, a placeholder under a key that takes none,
            or a malformed brace. ``identifier=True`` is set with a
            ``default``, or on an annotation that accepts ``None`` or is not
            exactly ``str``, ``int`` or ``uuid.UUID``. One of ``converter`` and
            ``serializer`` is set and neither the field nor its shared type
            sets the other. Either is set on a legal field type or with
            ``choices``, is not callable, or is an ``async def`` or a
            generator function. The serializer's return annotation is
            missing, does not evaluate, or is neither a scalar type nor a
            free-form JSON form.
        ValidationError: When the class is created, or in ``Domain.init()`` for
            an annotation quoted as a whole that does not resolve before then: a
            value bound is
            NaN, infinite or too large for the IR to write.
        TypeError: A removed or unknown keyword is passed.
    """
    refuse_unknown_options("field", unknown)
    _check_one_default(default, default_factory)
    if default_factory is not None:
        _check_factory_signature(default_factory)
    declared: dict[str, Any] = {
        "max_length": max_length,
        "min_length": min_length,
        "min_value": min_value,
        "max_value": max_value,
        "greater_than": greater_than,
        "less_than": less_than,
        "precision": precision,
        "scale": scale,
        "pattern": pattern,
        "choices": choices,
        "unique": unique or None,
        "identifier": identifier or None,
        "sanitize": sanitize,
        "validators": list(validators) or None,
        "description": description or None,
        "deprecated": deprecated,
        "renamed_from": renamed_from,
        # ``None`` drops the keyword, so only ``init=False`` and
        # ``frozen=True`` reach the spec.
        "init": False if init is False else None,
        "frozen": True if frozen is True else None,
        # A copy, so a change to the caller's dict skips no class-creation check.
        "error_messages": (
            dict(error_messages) if isinstance(error_messages, dict) else error_messages
        ),
        "transitions": transitions,
        "via": via,
        "converter": converter,
        "serializer": serializer,
    }
    options = {
        keyword: value for keyword, value in declared.items() if value is not None
    }
    return _FieldDeclaration(default, default_factory, options)


# Passed to ``timestamp()``, these give the field a second source of its value.
_TIME_ROLE_REFUSED = ("default", "default_factory")


@_records_passed_keywords
def timestamp(
    *,
    on: TimeRole,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: ErrorMessages | None = None,
    transitions: Mapping[Any, Sequence[Any]] | None = None,
    **refused: Never,
) -> Any:
    """Declare a ``datetime.datetime`` field whose value Protean sets from the domain clock.

    ``placed_at: datetime.datetime = timestamp(on="create")`` declares a field
    that holds the time its object was built. With ``on="save"``, the field
    also takes the time of each save. The time comes from the domain's clock
    as an aware UTC datetime, and from the system clock outside a domain
    context.

    Outside event sourcing, the constructor fills every time-role field the
    caller gives no value for, from one reading of the clock, so a new object holds equal
    ``on="create"`` and ``on="save"`` values until its first save. A value the caller
    passes or assigns is kept, and a passed ``None`` fails validation. The
    constructor of an entity raises ``IncorrectUsageError`` while its
    ``part_of`` chain names a class by string that ``Domain.init()`` has not
    resolved, or holds a class that is not registered. A repository load
    keeps the stored values. Before each save of an aggregate, an entity or
    a projection, and before a ``Cache.add`` of a projection, Protean sets each ``on="save"`` field to the clock time. A
    save with ``apply_hooks=False`` skips it. Aggregate enrichers run after
    it, so an enricher may set the field. A process manager fills both roles
    when it starts and refreshes ``on="save"`` at each transition.

    On an event-sourced aggregate and its entities, the time comes from the
    applied event's ``headers.time``, so a replay restores the same values.
    Before the ``@apply`` method runs, Protean sets the aggregate's
    ``on="save"`` fields and its unset ``on="create"`` fields. A child added
    inside the method takes the same time. A child whose field the method
    assigns takes the time in its ``on="save"`` fields, unless the method
    assigns them. The constructor refuses a time-role value, and an
    assignment outside an ``@apply`` method raises. A read of a field that
    holds no value raises, such as before the first event or on a child no
    ``@apply`` method added.

    ``on`` is required. The other keywords are those of
    [`field()`][protean.fields.spec.field], with the same meaning, except
    ``converter`` and ``serializer``, which do not fit ``datetime.datetime``.

    Raises:
        TypeError: ``on`` is missing, or ``default``, ``default_factory``, a
            removed keyword or an unknown keyword is passed.
        IncorrectUsageError: ``on`` is neither ``"create"`` nor ``"save"``,
            or ``on="save"`` is passed with ``frozen=True`` or
            ``identifier=True``. When the class
            is created: the annotation is not ``datetime.datetime``, it
            accepts ``None``, ``on="save"`` is set on a value object, a
            command, an event or a query, or a shared type holds the
            ``timestamp()`` call. Every check ``field()`` runs on its
            keywords applies too.
    """
    refuse_referenced_as(refused)
    for keyword in _TIME_ROLE_REFUSED:
        if keyword in refused:
            raise TypeError(
                f"timestamp() got `{keyword}`. The time role fills the value "
                f"from the domain clock, so the field takes no `{keyword}`. "
                f"Remove `{keyword}`."
            )
    if refused:
        raise TypeError(
            f"timestamp() got an unexpected keyword argument `{next(iter(refused))}`."
        )
    # A ``str`` subclass could override ``__eq__`` and pass the membership test.
    if type(on) is not str or on not in _TIME_ROLES:
        raise IncorrectUsageError(
            f'timestamp() got `on={on!r}`. `on` takes `"create"` or `"save"`.'
        )
    if on == "save" and frozen is True:
        raise IncorrectUsageError(
            'timestamp(on="save") got `frozen=True`. The value changes at each '
            "save, and a frozen field never changes after it is built. Use "
            '`on="create"`, or remove `frozen`.'
        )
    if on == "save" and identifier is True:
        raise IncorrectUsageError(
            'timestamp(on="save") got `identifier=True`. The value changes at '
            "each save, and an identifier never changes after it is set. Use "
            '`on="create"`, or a separate identifier field.'
        )
    declaration: _FieldDeclaration = field(
        max_length=max_length,
        min_length=min_length,
        min_value=min_value,
        max_value=max_value,
        greater_than=greater_than,
        less_than=less_than,
        precision=precision,
        scale=scale,
        pattern=pattern,
        choices=choices,
        unique=unique,
        identifier=identifier,
        sanitize=sanitize,
        validators=validators,
        description=description,
        deprecated=deprecated,
        renamed_from=renamed_from,
        init=init,
        frozen=frozen,
        error_messages=error_messages,
        transitions=transitions,
    )
    declaration.options["time_role"] = on
    return declaration


# The runtime signature hides the parameters, so type checkers read this one.
if TYPE_CHECKING:

    def auto(
        *,
        max_length: int | None = None,
        min_length: int | None = None,
        min_value: float | decimal.Decimal | None = None,
        max_value: float | decimal.Decimal | None = None,
        greater_than: float | decimal.Decimal | None = None,
        less_than: float | decimal.Decimal | None = None,
        precision: int | None = None,
        scale: int | None = None,
        pattern: str | None = None,
        choices: list[Any] | None = None,
        unique: bool = False,
        identifier: bool = False,
        sanitize: bool | None = None,
        validators: Iterable[Callable[..., Any]] = (),
        description: str = "",
        deprecated: str | dict[str, Any] | None = None,
        renamed_from: str | list[str] | tuple[str, ...] | None = None,
        init: bool = True,
        frozen: bool = False,
        error_messages: ErrorMessages | None = None,
        transitions: Mapping[Any, Sequence[Any]] | None = None,
    ) -> Any:
        """Declare a field whose value comes from the domain's identity settings."""
        ...

else:

    def auto(**kwargs: Any) -> Any:
        """Declare a field whose value comes from the domain's identity settings.

        The annotation states the field's type. ``auto`` takes the options of
        ``field()``, and each option must fit that type. ``default`` and
        ``default_factory`` raise ``TypeError``.
        """
        if "default" in kwargs or "default_factory" in kwargs:
            raise TypeError(
                "auto() generates its value and takes neither `default` nor "
                "`default_factory`. Use `field(default_factory=...)` for a custom "
                "default."
            )
        declaration = field(**kwargs)
        declaration._auto = True
        return declaration


_NUMERIC_TYPES: tuple[type, ...] = (int, float, decimal.Decimal)

# The annotated types each ``field()`` rule keyword fits, compared exactly.
# ``transitions`` is missing here because it fits any Enum class, which
# ``_check_options_fit`` checks. ``_LENGTH_KEYWORDS`` fit the types that
# ``_keyword_misfit`` names, and ``_check_choices_type_form`` refuses some
# types for ``choices``. Any other keyword missing here fits any type.
_KEYWORD_FITS: dict[str, tuple[type, ...]] = {
    "pattern": (str,),
    "sanitize": (str,),
    "min_value": _NUMERIC_TYPES,
    "max_value": _NUMERIC_TYPES,
    "greater_than": _NUMERIC_TYPES,
    "less_than": _NUMERIC_TYPES,
    "precision": (decimal.Decimal,),
    "scale": (decimal.Decimal,),
}

# These fit ``str`` and every type ``_is_collection_type`` accepts.
_LENGTH_KEYWORDS = ("max_length", "min_length")

# These fit only a class outside the legal field types.
_CONVERSION_KEYWORDS = ("converter", "serializer")

# Two keywords that each bound the same side of the value.
_ONE_SIDE_BOUNDS = (("min_value", "greater_than"), ("max_value", "less_than"))


def _keyword_misfit(keyword: str, python_type: Any) -> str | None:
    """Return the types ``keyword`` fits, as text, when ``python_type`` is not one of them.

    Returns ``None`` when the keyword fits the type or fits any type.
    """
    if keyword in _LENGTH_KEYWORDS:
        if python_type is str or _is_collection_type(python_type):
            return None
        return "`str`, `list`, `set`, `dict` and `dict[str, Any] | list[Any]`"
    fits = _KEYWORD_FITS.get(keyword)
    # ``is``, not ``issubclass``: ``bool`` subclasses ``int``, and a ``str``
    # Enum subclasses ``str``.
    if fits is None or any(python_type is tp for tp in fits):
        return None
    return ", ".join(f"`{tp.__name__}`" for tp in fits)


def _check_options_fit(
    owner: str, name: str, options: Mapping[str, Any], annotation: Any
) -> None:
    """Raise when a ``field()`` option does not fit the field's annotated type.

    Raises:
        IncorrectUsageError: A rule keyword does not fit the type, a bound is
            a ``bool``, an inclusive and an exclusive bound limit the same
            side, ``pattern`` is not a string, does not compile or opens
            with a global flag, ``choices`` has a form ``_check_choices_form``
            refuses, or ``transitions`` is set and the type is not an Enum
            class. ``via`` is set, which fits only a child entity field.
            ``converter`` or ``serializer`` is set on a legal field type, or
            with ``choices``.
    """
    if "via" in options:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `via`, and its annotation is "
            f"`{_type_name(annotation)}`. `via` fits only a child entity field: "
            f"`list[Child]`, `Child` or `Child | None`."
        )
    python_type = _split_optional(annotation)[0]
    _check_keyword_types(owner, name, options, annotation, python_type)
    _check_conversion_fits(owner, name, options, annotation, python_type)
    _check_bounds_form(owner, name, options)
    if "pattern" in options:
        _check_pattern(f"Field `{name}`", options["pattern"])
    if "choices" in options:
        _check_choices_form(owner, name, options["choices"])
    if "transitions" in options and not _is_enum_class(python_type):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `transitions`, and its "
            f"annotation is `{_type_name(annotation)}`. `transitions` fits only "
            f"an Enum class, alone or with `| None`."
        )


def _check_conversion_fits(
    owner: str,
    name: str,
    options: Mapping[str, Any],
    annotation: Any,
    python_type: Any,
) -> None:
    """Raise when ``converter`` or ``serializer`` is set on a legal field type or with ``choices``, or is no plain callable."""
    declared = [keyword for keyword in _CONVERSION_KEYWORDS if keyword in options]
    if not declared:
        return
    named = " and ".join(f"`{keyword}`" for keyword in declared)
    if not is_custom_class(python_type):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares {named}, and its annotation "
            f"is `{_type_name(annotation)}`. A converter and a serializer fit "
            f"only a class outside the legal field types. To check the value, "
            f"pass `validators=[...]`."
        )
    if "choices" in options:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `choices` and {named}. "
            f"The `converter` checks the value in place of `choices`. Remove "
            f"`choices`, and raise `ValueError` in the converter for a value it "
            f"refuses."
        )
    for keyword in declared:
        check_conversion_callable(owner, name, keyword, options[keyword])


def _is_type_checked(keyword: str) -> bool:
    return (
        keyword in _KEYWORD_FITS
        or keyword in _LENGTH_KEYWORDS
        or keyword in _CONVERSION_KEYWORDS
        or keyword == "choices"
    )


def _check_keyword_types(
    owner: str,
    name: str,
    options: Mapping[str, Any],
    annotation: Any,
    python_type: Any,
) -> None:
    """Raise when a rule keyword in ``options`` does not fit ``python_type``."""
    for keyword in options:
        if _is_type_checked(keyword) and isinstance(python_type, ForwardRef):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{keyword}`, and its "
                f"annotation holds the quoted type "
                f"`{python_type.__forward_arg__!r}`. Write the type without "
                f"quotes, so `{keyword}` can be checked against it."
            )
        if keyword in _BOUND_NAMES and "serializer" in options:
            # ``_declared_conversion`` checks the bound against the
            # serializer's return type.
            continue
        allowed = _keyword_misfit(keyword, python_type)
        if allowed is not None:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{keyword}`, and its "
                f"annotation is `{_type_name(annotation)}`. `{keyword}` fits "
                f"only {allowed}."
            )


def _check_bounds_form(owner: str, name: str, options: Mapping[str, Any]) -> None:
    for bound in _BOUND_NAMES:
        if isinstance(options.get(bound), bool):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{bound}` as "
                f"`{options[bound]}`. A bound takes a number."
            )
    for inclusive, exclusive in _ONE_SIDE_BOUNDS:
        if inclusive in options and exclusive in options:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares both `{inclusive}` and "
                f"`{exclusive}`, which bound the same side of the value. Keep one."
            )


def _check_counts(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when ``max_length`` or ``min_length`` is not a count, or the limits leave no length.

    Raises:
        IncorrectUsageError: A limit is not an ``int`` of zero or more,
            ``min_length`` is above ``max_length``, or the floor of 1 on an
            annotated field refuses ``max_length=0`` or a ``""`` choice.
    """
    for keyword in _LENGTH_KEYWORDS:
        count = getattr(spec, keyword)
        # ``type() is int`` refuses ``True``, which Pydantic would read as 1.
        if count is not None and (type(count) is not int or count < 0):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{keyword}` as "
                f"`{count!r}`. `{keyword}` takes a whole number of zero or more."
            )
    if (
        spec.max_length is not None
        and spec.min_length is not None
        and spec.min_length > spec.max_length
    ):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `min_length` as "
            f"{spec.min_length}, above its `max_length` of {spec.max_length}, "
            f"so no value fits."
        )
    # A field such as ``FieldSpec(str)`` keeps its behaviour.
    if (
        spec._accepts_none is not None
        and spec.min_length is None
        and _effective_min_length(spec)
    ):
        _check_implicit_floor(owner, name, spec)


def _bare_type(python_type: Any, seen: tuple[TypeAliasType, ...] = ()) -> Any:
    """Return the type under ``| None``, ``Annotated``, a ``NewType`` and a ``type`` statement."""
    tp = _split_optional(python_type)[0]
    if get_origin(tp) is Annotated:
        return _bare_type(get_args(tp)[0], seen)
    if isinstance(tp, NewType):
        return _bare_type(tp.__supertype__, seen)
    if isinstance(tp, TypeAliasType) and tp not in seen:
        value = _alias_value(tp)
        return tp if value is _UNRESOLVED else _bare_type(value, (*seen, tp))
    return tp


def holds_decimal(python_type: Any, *, in_items: bool) -> bool:
    """Return whether the type is ``Decimal`` or a union with ``Decimal`` in it.

    With ``in_items``, a collection whose items hold ``Decimal`` counts too.
    """
    pending = [python_type]
    seen: list[Any] = []
    while pending:
        tp = _bare_type(pending.pop())
        if tp is decimal.Decimal:
            return True
        # A type that refers to itself, as JSON does, has no end to unwrap.
        if not any(tp is earlier for earlier in seen):
            seen.append(tp)
            if in_items or _is_union(tp):
                pending.extend(get_args(tp))
    return False


def _check_decimal_digits(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when a field that holds ``Decimal``, or its item spec, sets digit counts it cannot take.

    A spec passed as ``content_type``, such as the item spec of a legacy
    list field, is checked under the field's name.

    Raises:
        IncorrectUsageError: A ``Decimal`` sets only one of ``precision`` and
            ``scale``, or a union of several types or a collection that holds
            ``Decimal`` sets either.
    """
    if spec.precision is not None or spec.scale is not None:
        if _bare_type(spec.python_type) is decimal.Decimal:
            _check_digits_are_paired(owner, name, spec)
        else:
            _refuse_digits_beside_other_types(owner, name, spec)
    if isinstance(spec.content_type, FieldSpec):
        _check_decimal_digits(owner, name, spec.content_type)


def _check_digits_are_paired(owner: str, name: str, spec: FieldSpec) -> None:
    if spec.precision is not None and spec.scale is not None:
        return
    declared, missing = (
        ("precision", "scale") if spec.scale is None else ("scale", "precision")
    )
    raise IncorrectUsageError(
        f"Field `{name}` of `{owner}` declares `{declared}` and no "
        f"`{missing}`. Declare both, as in `precision=19, scale=4`, or neither."
    )


def _refuse_digits_beside_other_types(owner: str, name: str, spec: FieldSpec) -> None:
    if not holds_decimal(spec.python_type, in_items=True):
        return
    declared = "scale" if spec.precision is None else "precision"
    remedy = (
        "A field that holds several types takes neither."
        if holds_decimal(spec.python_type, in_items=False)
        else "To limit each item, use a shared type such as "
        "`type Price = Annotated[Decimal, field(precision=19, scale=4)]` as the "
        "item type."
    )
    raise IncorrectUsageError(
        f"Field `{name}` of `{owner}` declares `{declared}`, and its type is "
        f"`{_type_name(spec.python_type)}`. `precision` and `scale` fit only "
        f"`Decimal`, alone or with `| None`. {remedy}"
    )


def _check_implicit_floor(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when the floor of 1 on an annotated field refuses a value the field declares.

    Raises:
        IncorrectUsageError: ``max_length`` is 0, or ``""`` is one of the
            field's choices.
    """
    if spec.max_length == 0:
        conflict = "declares `max_length` as 0"
    elif spec.choices is not None and "" in _choice_values(
        spec.choices, spec.python_type
    ):
        conflict = 'declares the choice `""`'
    else:
        return
    raise IncorrectUsageError(
        f"Field `{name}` of `{owner}` {conflict}, and with no `min_length` it "
        f"refuses an empty value. To allow an empty value, add `min_length=0`."
    )


# The checks that a field declares by an argument of the same name.
_ARGUMENT_KEYS = (
    "max_length",
    "min_length",
    "min_value",
    "max_value",
    "greater_than",
    "less_than",
    "precision",
    "scale",
    "pattern",
    "choices",
    "unique",
    "frozen",
    "transitions",
)

# The checks that carry no limit, so their texts take no placeholder.
_NO_LIMIT_KEYS = ("required", "type", "unique", "frozen")


def _takes_required_text(spec: FieldSpec) -> bool:
    """Return whether the field refuses a missing or empty value with no ``min_length``."""
    return (
        spec.required
        or (spec.min_length is None and bool(_effective_min_length(spec)))
        or _has_item_floor(spec)
    )


def _declares_check(spec: FieldSpec, key: str) -> bool:
    if key == "type":
        return True
    if key == "required":
        return _takes_required_text(spec)
    if key == "unique":
        return spec.unique or spec.identifier
    if key == "frozen":
        return spec.frozen
    if key in _ARGUMENT_KEYS:
        return getattr(spec, key) is not None
    return False


def _format_text(spec: FieldSpec, key: str, text: str) -> str:
    """Return ``text`` with its ``{key}`` placeholder replaced by the declared value."""
    if key in _NO_LIMIT_KEYS:
        return text.format()
    # The normalized map holds Enum values in place of the declared members.
    value = spec._declared_transitions if key == "transitions" else getattr(spec, key)
    return text.format(**{key: value})


def _check_error_messages(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when ``error_messages`` names a check the field lacks, or a text is malformed.

    Raises:
        IncorrectUsageError: ``error_messages`` is not a dict of strings, a key
            names no check the field declares, or a text names a placeholder
            other than its own key, has one under ``required``, ``type``,
            ``unique`` or ``frozen``, or has an unbalanced brace, or the
            field's ``content_type`` declares ``error_messages``.
    """
    _check_content_error_messages(owner, name, spec)
    texts = spec.error_messages
    if texts is None:
        return
    if not isinstance(texts, dict) or not all(
        isinstance(key, str) and isinstance(text, str) for key, text in texts.items()
    ):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `error_messages` as "
            f"`{texts!r}`. `error_messages` takes a dict of texts keyed by check."
        )
    for key, text in texts.items():
        if not _declares_check(spec, key):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` has an `error_messages` text under "
                f"`{key}`, and the field has no `{key}` check. A key is an "
                f"argument that declares a check on the field, such as "
                f"`max_length`, or `type`. `required` fits a required field, "
                f"or a field that refuses an empty value with no declared "
                f"`min_length`."
            )
        _check_text_placeholders(owner, name, spec, key, text)


def _check_content_error_messages(owner: str, name: str, spec: FieldSpec) -> None:
    content = spec.content_type
    while isinstance(content, FieldSpec):
        if content.error_messages is not None:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `error_messages` on its "
                f"`content_type`. Declare the texts on the field itself, where "
                f"`required` and `type` cover its items."
            )
        content = content.content_type


def _check_text_placeholders(
    owner: str, name: str, spec: FieldSpec, key: str, text: str
) -> None:
    allowed = () if key in _NO_LIMIT_KEYS else (key,)
    try:
        names = [
            field_name
            for _, field_name, _, _ in string.Formatter().parse(text)
            if field_name is not None
        ]
        unknown = next((n for n in names if n not in allowed), None)
        if unknown is None:
            # A format spec such as ``{max_length:{width}}`` hides a name from
            # the parse, so the text is formatted once here.
            _format_text(spec, key, text)
    except (ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` has an `error_messages` text under "
            f"`{key}` that does not format: {exc}. Write `{{{{` and `}}}}` for "
            f"a literal brace."
        ) from exc
    if unknown is not None:
        own = "no placeholder" if not allowed else f"only `{{{key}}}`"
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` has an `error_messages` text under "
            f"`{key}` with the placeholder `{{{unknown}}}`. A text under "
            f"`{key}` takes {own}."
        )


def custom_error_text(model: Any, error: Any) -> str | None:
    """Return the field's own text for a Pydantic error, or ``None`` when it sets none.

    ``model`` is the class that raised. ``error`` is one entry of the Pydantic
    ``ValidationError.errors()``. The text comes from the ``error_messages`` of
    the field the error is located on, under the key of the check that failed.
    An error inside one item of a field typed with a shared item type takes the
    item's text first.
    """
    loc = error["loc"]
    if model is None or not loc:
        return None
    spec = getattr(model, "__protean_field_meta__", {}).get(loc[0])
    if spec is None:
        return None
    item_text = _shared_item_text(spec, error)
    if item_text is not None:
        return item_text
    if not spec.error_messages:
        return None
    key = _error_key(spec, error)
    if key is None:
        return None
    text = spec.error_messages.get(key)
    if text is None:
        return None
    return _format_text(spec, key, text)


def _shared_item_text(spec: FieldSpec, error: Any) -> str | None:
    """Return the shared item type's text for an error inside one item, or ``None``."""
    item_spec = spec._item_spec
    loc = error["loc"]
    if item_spec is None or not item_spec.error_messages or len(loc) < 2:
        return None
    # Pydantic locates an error on a dict key after the key, under ``[key]``.
    if len(loc) > 2 and loc[2] == "[key]":
        return None
    key = _error_key(item_spec, {**error, "loc": (loc[0], *loc[2:])})
    text = None if key is None else item_spec.error_messages.get(key)
    if key is None or text is None:
        return None
    return _format_text(item_spec, key, text)


def field_text(owner: type, field_name: str, key: str) -> str | None:
    """Return the ``error_messages`` text of ``field_name`` on ``owner`` under ``key``.

    Returns ``None`` when the field sets no text under ``key``.
    """
    spec = getattr(owner, "__protean_field_meta__", {}).get(field_name)
    if spec is None or not spec.error_messages or key not in spec.error_messages:
        return None
    return _format_text(spec, key, spec.error_messages[key])


def empty_value_fix(model: Any, error: Any) -> str:
    """Return the sentence that names how a field accepts the empty value in ``error``.

    For an empty list or set item, the sentence names a shared type for the items.

    Returns ``""`` when ``error`` is from another check, such as a ``validators``
    callable that raises the same Pydantic error type, for an identifier, and
    when the ``field()`` of the value declares its own ``min_length``. The
    ``field()`` of an item is the one in its shared type, so the ``min_length`` of
    the list or set does not count for it.
    """
    loc = error["loc"]
    if model is None or not loc or error["type"] not in _TOO_SHORT_ERRORS:
        return ""
    # A validator can raise Pydantic's length error types with no ``min_length``.
    ctx = error.get("ctx", {})
    if ctx.get(_CALLABLE_MARK):
        return ""
    if loc[0] == getattr(model, _ID_FIELD_NAME, None):
        return ""
    spec = getattr(model, "__protean_field_meta__", {}).get(loc[0])
    if spec is not None and len(loc) > 1:
        spec = spec._item_spec
    # Pydantic reports the framework's floor of 1 and a declared one alike. A
    # field that a plain mixin declares with no ``field()`` has no spec, and its
    # floor can replace a declared 0.
    if ctx.get("min_length") != 1 or (spec is not None and spec.min_length == 1):
        return ""
    if len(loc) > 1:
        return (
            ". To accept an empty item, set `min_length=0` in a shared type for "
            "the items"
        )
    return ". To accept an empty value, set `min_length=0` on the field"


# The key of each Pydantic error that one argument's check raises.
_KEY_BY_ERROR = {
    "string_too_long": "max_length",
    "too_long": "max_length",
    "greater_than_equal": "min_value",
    "less_than_equal": "max_value",
    "greater_than": "greater_than",
    "less_than": "less_than",
    "decimal_max_digits": "precision",
    "decimal_whole_digits": "precision",
    "decimal_max_places": "scale",
}

_TOO_SHORT_ERRORS = ("string_too_short", "too_short")


def _error_key(spec: FieldSpec, error: Any) -> str | None:
    """Return the ``error_messages`` key of the check that raised ``error``.

    Returns ``None`` for a ``validators`` failure, which keeps its own text.
    """
    cause = error.get("ctx", {}).get("error")
    if isinstance(cause, _PatternMismatch):
        return "pattern"
    if isinstance(
        cause, (_FieldValidatorError, _CallableValueError, _CallableAssertionError)
    ) or error.get("ctx", {}).get(_CALLABLE_MARK):
        return None
    kind = error["type"]
    # Pydantic names the failed member of a union such as ``dict | list``
    # after the field name.
    inner_loc = error["loc"][2 if _is_union(spec.python_type) else 1 :]
    if inner_loc:
        # An error inside the value: a list or set item, or a dict key or value.
        return _item_error_key(spec, kind)
    if kind == "missing":
        return "required"
    return _value_error_key(spec, kind, error.get("input"))


def _is_union(python_type: Any) -> bool:
    origin = get_origin(python_type)
    return origin is types.UnionType or origin is Union


def _item_error_key(spec: FieldSpec, kind: str) -> str:
    """Return the key of an error on one item of a list or set.

    Only the empty-item floor has its own key.
    """
    if kind in _TOO_SHORT_ERRORS and _has_item_floor(spec):
        return "required"
    return "type"


def _value_error_key(spec: FieldSpec, kind: str, value: Any) -> str:
    """Return the key of an error on the field's whole value."""
    if value is None:
        return "required" if _takes_required_text(spec) else "type"
    if kind in _TOO_SHORT_ERRORS:
        # Pydantic reports the floor and a declared ``min_length`` alike.
        return "required" if spec.min_length is None else "min_length"
    if kind in ("literal_error", "enum"):
        return _choice_error_key(spec, value)
    return _KEY_BY_ERROR.get(kind, "type")


def _choice_error_key(spec: FieldSpec, value: Any) -> str:
    """Return the key of a value outside the field's choices or Enum.

    Only a value of the annotated type takes ``choices``. An empty ``str`` below
    the field's length floor takes the key of that floor, and any other value
    takes ``type``.
    """
    if spec.choices is None:
        return "type"
    if value == "" and _holds_text(spec) and _effective_min_length(spec):
        return "required" if spec.min_length is None else "min_length"
    try:
        _choice_kind_adapter(spec.python_type).validate_python(value)
    except PydanticValidationError:
        return "type"
    return "choices"


@functools.cache
def _choice_kind_adapter(python_type: Any) -> TypeAdapter[Any]:
    return TypeAdapter(python_type)


def _check_choices_form(owner: str, name: str, choices: Any) -> None:
    """Raise when ``field(choices=...)`` is not a non-empty list.

    Raises:
        IncorrectUsageError: ``choices`` is an Enum class, a tuple, any other
            value that is not a list, or an empty list.
    """
    declarer = f"Field `{name}` of `{owner}`"
    if isinstance(choices, type) and issubclass(choices, Enum):
        raise IncorrectUsageError(
            f"{declarer} declares the Enum `{choices.__name__}` as `choices`. "
            f"Annotate the field with the Enum instead, as in "
            f"`{name}: {choices.__name__}`."
        )
    if isinstance(choices, tuple):
        listed = ", ".join(_choice_text(choice) for choice in choices)
        raise IncorrectUsageError(
            f"{declarer} declares `choices` as a tuple. `choices` takes a list, "
            f"as in `choices=[{listed}]`."
        )
    if not isinstance(choices, list):
        raise IncorrectUsageError(
            f"{declarer} declares `choices` as {choices!r}. `choices` takes a "
            f"non-empty list of values of the field's type."
        )
    if not choices:
        raise IncorrectUsageError(
            f"{declarer} declares `choices` as an empty list, which accepts no "
            f"value. List the values the field accepts."
        )


def _check_choices_type_form(declarer: str, python_type: Any) -> None:
    """Raise when no value can have exactly ``python_type`` as a choice needs.

    Raises:
        IncorrectUsageError: The type is a ``list``, ``set``, ``dict``, a
            union of ``list`` and ``dict`` types, any other union, ``Any``, a
            ``Literal`` or a ``NewType``.
    """
    if _is_collection_type(python_type):
        raise IncorrectUsageError(
            f"{declarer} is a `{_type_name(python_type)}` and declares "
            f"`choices`. A choice is a value of the field's type, which is a "
            f"whole collection. Limit each item with an Enum item type, as in "
            f"`{_enum_item_form(python_type)}`."
        )
    # ``Any`` is a class from Python 3.11, and no value has it as its type.
    if python_type is Any or not isinstance(python_type, type):
        raise IncorrectUsageError(
            f"{declarer} declares `choices` on the type "
            f"`{_type_name(python_type)}`, and no value has exactly this type. "
            f"Annotate the field with one type, such as `str` or `int`."
        )


def _choice_text(choice: Any) -> str:
    # Double quotes match the list a user writes in Python source.
    return json.dumps(choice) if isinstance(choice, str) else repr(choice)


def _enum_item_form(python_type: Any) -> str:
    origin = get_origin(python_type) or python_type
    if origin is set:
        return "set[Size]"
    if origin is dict:
        return "dict[str, Size]"
    return "list[Size]"


def _check_choice_types(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when a choice of the field, or of its item spec, has another type than the field.

    A status field takes the values of its Enum, of any type, and is skipped.
    A spec passed as ``content_type``, such as the item spec of a legacy
    list field, is checked under the field's name.

    Raises:
        IncorrectUsageError: The field's type is one that
            ``_check_choices_type_form`` refuses, the type of a choice is
            not exactly the field's type, with ``None`` removed, or a choice
            is a ``time`` with a ``tzinfo``.
    """
    if spec.choices is not None and spec.field_kind != "status":
        _check_choices_type_form(f"Field `{name}` of `{owner}`", spec.python_type)
        for choice in _choice_values(spec.choices, spec.python_type):
            if type(choice) is not spec.python_type:
                raise IncorrectUsageError(
                    f"Field `{name}` of `{owner}` declares the choice "
                    f"{choice!r}, of type `{type(choice).__name__}`. Each "
                    f"choice takes a value of exactly the field's type, "
                    f"`{_type_name(spec.python_type)}`."
                )
            if isinstance(choice, _dt.time) and choice.tzinfo is not None:
                raise IncorrectUsageError(
                    f"Field `{name}` of `{owner}` declares the choice "
                    f"{choice!r}. {AWARE_TIME_MESSAGE}."
                )
    if isinstance(spec.content_type, FieldSpec):
        _check_choice_types(owner, name, spec.content_type)


def _is_enum_class(tp: Any) -> TypeGuard[type[Enum]]:
    return isinstance(tp, type) and issubclass(tp, Enum)


def _check_transition_states(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when a state in the field's transition map is not a member of its Enum.

    A field of kind ``status`` names its Enum in ``choices`` and also accepts the value
    of a member. Any other field names its Enum in its annotation and accepts
    members only.

    Raises:
        IncorrectUsageError: The map is not a mapping from each state to a list
            of states, the field has no Enum, or a state is neither a member
            nor, on a field of kind ``status``, the value of a member.
    """
    declared = spec._declared_transitions
    if declared is None:
        return
    shape_error = _transitions_shape_error(declared)
    if shape_error is not None:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `transitions` {shape_error}. "
            f"`transitions` takes a mapping from each state to a list of states."
        )
    takes_values = _is_enum_class(spec.choices)
    enum_cls = spec.choices if takes_values else spec.python_type
    if not _is_enum_class(enum_cls):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `transitions` and has no Enum "
            f"type. `transitions` fits only an Enum field."
        )
    bad = _states_outside(enum_cls, declared, takes_values=takes_values)
    if bad:
        kind = "members or member values" if takes_values else "members"
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `transitions` with states "
            f"that are not {kind} of `{enum_cls.__name__}`: {', '.join(bad)}."
        )


def _states_outside(
    enum_cls: type[Enum], declared: Mapping[Any, Iterable[Any]], *, takes_values: bool
) -> list[str]:
    member_values = [member.value for member in enum_cls]
    bad: list[str] = []
    for source, targets in declared.items():
        for state in (source, *targets):
            fits = isinstance(state, enum_cls) or (
                takes_values and not isinstance(state, Enum) and state in member_values
            )
            shown = _state_name(state)
            if not fits and shown not in bad:
                bad.append(shown)
    return bad


def _transitions_shape_error(transitions: Any) -> str | None:
    if not isinstance(transitions, Mapping):
        return f"as a `{type(transitions).__name__}`"
    for source, targets in transitions.items():
        if isinstance(targets, (str, bytes)) or not isinstance(targets, Iterable):
            return f"with targets of {_state_name(source)} that are not a list"
    return None


def _state_name(state: Any) -> str:
    if isinstance(state, Enum):
        return f"`{type(state).__name__}.{state.name}`"
    return f"`{state!r}`"


def refuse_transitions(
    cls: type, kind: str, specs: Mapping[str, FieldSpec] | None = None
) -> None:
    """Raise when a field of ``cls`` declares a transition map.

    ``kind`` names the element kind in the message, such as ``"A command"``.
    ``specs`` defaults to the fields already installed on ``cls``.

    Raises:
        IncorrectUsageError: A field declares ``transitions``.
    """
    if specs is None:
        specs = getattr(cls, "__protean_field_meta__", {})
    for name, spec in specs.items():
        if spec.transitions is not None:
            raise IncorrectUsageError(
                f"Field `{name}` of `{cls.__name__}` declares `transitions`. "
                f"{kind} never changes after it is built, so it takes no "
                f"transition map. Remove `transitions`."
            )


def refuse_frozen(
    cls: type, kind: str, specs: Mapping[str, FieldSpec] | None = None
) -> None:
    """Raise when a field of ``cls`` declares ``frozen``.

    ``kind`` names the element kind in the message, such as ``"A command"``.
    ``specs`` defaults to the fields already installed on ``cls``.

    Raises:
        IncorrectUsageError: A field declares ``frozen=True``.
    """
    if specs is None:
        specs = getattr(cls, "__protean_field_meta__", {})
    for name, spec in specs.items():
        if spec.frozen:
            raise IncorrectUsageError(
                f"Field `{name}` of `{cls.__name__}` declares `frozen`. "
                f"{kind} never changes after it is built, so `frozen` adds "
                f"nothing. Remove `frozen`."
            )


def refuse_save_time_role(
    cls: type, kind: str, specs: Mapping[str, FieldSpec] | None = None
) -> None:
    """Raise when a field of ``cls`` declares ``timestamp(on="save")``.

    ``kind`` names the element kind in the message, such as ``"A command"``.
    ``specs`` defaults to the fields already installed on ``cls``.

    Raises:
        IncorrectUsageError: A field declares ``timestamp(on="save")``.
    """
    if specs is None:
        specs = getattr(cls, "__protean_field_meta__", {})
    for name, spec in specs.items():
        if spec.time_role == "save":
            raise IncorrectUsageError(
                f'Field `{name}` of `{cls.__name__}` declares `timestamp(on="save")`. '
                f"{kind} is never saved after it is built, so nothing refreshes "
                f'the value. Use `timestamp(on="create")`.'
            )


_IMMUTABLE_KINDS: dict[Any, str] = {
    DomainObjects.COMMAND: "A command",
    DomainObjects.EVENT: "An event",
    DomainObjects.QUERY: "A query",
}


def _refuse_deferred_immutable_options(cls: type, name: str, spec: FieldSpec) -> None:
    """Apply an immutable element kind's rules to one deferred field spec."""
    element_type = getattr(cls, "element_type", None)
    specs = {name: spec}
    kind = _IMMUTABLE_KINDS.get(element_type)
    if kind is not None:
        refuse_transitions(cls, kind, specs)
        refuse_frozen(cls, kind, specs)
        refuse_save_time_role(cls, kind, specs)
    elif element_type == DomainObjects.VALUE_OBJECT:
        refuse_save_time_role(cls, "A value object", specs)


def _check_pattern(declarer: str, pattern: Any) -> None:
    if not isinstance(pattern, str):
        raise IncorrectUsageError(
            f"{declarer} declares `pattern` as {pattern!r}. `pattern` takes "
            f"the regular expression as a string."
        )
    try:
        re.compile(pattern)
    except re.error as exc:
        raise IncorrectUsageError(
            f"{declarer} declares `pattern` as {pattern!r}, which is not a "
            f"valid regular expression: {exc}."
        ) from exc
    # The JSON Schema writes the pattern as ``^(?:<pattern>)$``. A global flag
    # such as ``(?i)`` must open the expression, so inside the group it fails
    # to compile.
    try:
        re.compile(f"^(?:{pattern})$")
    except re.error as exc:
        raise IncorrectUsageError(
            f"{declarer} declares `pattern` as {pattern!r}, which does not "
            f"compile inside an anchor: {exc}. Write the rule without a global "
            f"flag such as `(?i)`."
        ) from exc


# A bare annotation of one of these types, alone, in a ``list`` or ``set``, or
# as the value of a ``str``-keyed ``dict``, builds a spec with the checks of the
# matching ``FieldSpec``.
_FACTORY_TYPES: tuple[type, ...] = (
    str,
    int,
    float,
    bool,
    decimal.Decimal,
    _dt.date,
    _dt.datetime,
    # No factory declares ``bytes``, ``time`` or ``timedelta``. The spec carries
    # the reader of each: base64 text for ``bytes``, naive values only for
    # ``time``, and text with one reading for ``timedelta``.
    bytes,
    _dt.time,
    _dt.timedelta,
)

_ASSOCIATED_ELEMENTS = (DomainObjects.ENTITY, DomainObjects.AGGREGATE)

# The element kinds whose ``id`` field is the identifier.
_IDENTIFIED_ELEMENTS = (*_ASSOCIATED_ELEMENTS, DomainObjects.PROJECTION)

# The annotation of a field whose string annotation does not evaluate.
_UNRESOLVED = object()

# The class attribute that holds the ``field()`` declarations whose annotation
# did not resolve when the class was created.
DEFERRED_FIELDS = "__protean_deferred_fields__"

# The class attribute that names the fields whose annotation, with no
# ``field()``, did not resolve when the class was created.
_UNRESOLVED_FIELDS = "__protean_unresolved_fields__"

# The class attribute that maps each field in the class body whose annotation did not
# resolve when the class was created to its ``_LateDeclaration``.
_LATE_DECLARATIONS = "__protean_late_declarations__"

# The class attribute that names the class's own and inherited fields that waited for
# ``Domain.init()`` when the class was created.
_WAITING_FIELDS = "__protean_waiting_fields__"

# The class attribute that names the fields that ``Domain.init()`` built.
_BUILT_AT_INIT = "__protean_built_at_init__"

# The class attribute that holds each plain mixin annotation that did not resolve when
# the class was created, as a ``(mixin, name)`` pair.
_LATE_MIXIN_FIELDS = "__protean_late_mixin_fields__"

# The class attribute that maps the name of each ``field()`` taken from a plain mixin to
# that mixin, when the annotation holds a name that did not resolve.
_ADOPTED_FROM = "__protean_adopted_from__"

# The class attribute that maps the name of each ``field()`` taken from a plain mixin to
# that mixin.
_DECLARING_MIXINS = "__protean_declaring_mixins__"

# The class attribute that maps each field the class declares to the names quoted in its
# shared types.
_QUOTED_NAMES = "__protean_quoted_names__"

# The class attribute that holds the Pydantic validator the class had when
# ``Domain.init()`` added the check of a ``time`` or a ``timedelta`` to a field. A
# rebuild replaces the validator.
_UNCHECKED_VALIDATOR = "__protean_unchecked_validator__"

# Class attribute that maps each inherited field that takes only another default on
# the class to the class whose body holds that default. An entry in the class's own
# annotations for one of these names is no declaration of the field.
_REPLACED_DEFAULTS = "__protean_replaced_defaults__"


class _AnnotationReader:
    """Evaluate a class's string annotations, one at a time.

    A name resolves against the class body, then against the class's module.
    The class body leaves out the annotated names, so ``date: date`` reads the
    module's ``date``. A name local to the function that declares the class
    resolves only when ``enclosing`` holds it, after the class body and before
    the module.
    """

    def __init__(
        self,
        cls: type,
        own_annots: Mapping[str, Any],
        enclosing: Mapping[str, Any] | None = None,
    ) -> None:
        module = sys.modules.get(cls.__module__)
        self._globals: dict[str, Any] = dict(vars(module)) if module else {}
        self._locals = {
            **(enclosing or {}),
            **{k: v for k, v in vars(cls).items() if k not in own_annots},
        }

    def evaluate(self, annotation: Any) -> Any:
        """Return the annotation's value, or ``_UNRESOLVED`` when it does not evaluate."""
        # Under ``from __future__ import annotations``, ``count: "int"`` is stored
        # as ``"'int'"``, so a value can evaluate to another string.
        seen: set[str] = set()
        while isinstance(annotation, str):
            if annotation in seen:
                return _UNRESOLVED
            seen.add(annotation)
            try:
                annotation = eval(annotation, self._globals, self._locals)
            except Exception:  # noqa: BLE001 - a string can raise any error, such as NameError for a class declared later
                return _UNRESOLVED
        return annotation

    def inside(self, alias: TypeAliasType) -> "_AnnotationReader":
        """Return the reader for the value of the ``type`` statement ``alias``.

        A name there is a type parameter of ``alias``, then a name in the module
        of ``alias``, then a name that this reader resolves.
        """
        module = sys.modules.get(alias.__module__ or "")
        return _NamespaceReader(
            {
                **self._globals,
                **self._locals,
                **(vars(module) if module else {}),
                **{param.__name__: param for param in alias.__type_params__},
            }
        )


class _NamespaceReader(_AnnotationReader):
    """Evaluate string annotations against one namespace."""

    def __init__(self, namespace: Mapping[str, Any]) -> None:
        self._globals = dict(namespace)
        self._locals = {}


def evaluate_annotation(
    owner: str, name: str, annotation: Any, namespace: Mapping[str, Any]
) -> Any:
    """Return the annotation of field ``name`` of ``owner`` with each forward reference inside it evaluated in ``namespace``.

    Raises:
        IncorrectUsageError: A forward reference does not evaluate, such as
            ``"Address | LIMIT"`` where ``LIMIT`` is a number, or sits in a
            form other than a union, ``Annotated[...]`` or a generic.
    """
    resolved = _resolve_strings(annotation, _NamespaceReader(namespace))
    if resolved is _UNRESOLVED:
        written = (
            annotation.__forward_arg__
            if isinstance(annotation, ForwardRef)
            else annotation
        )
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` is annotated `{written}`, "
            f"which does not evaluate to a type."
        )
    return resolved


def holds_forward_reference(annotation: Any) -> bool:
    """Return whether ``annotation`` holds a string or a ``ForwardRef``."""
    return _holds_string(annotation)


def _split_optional(annotation: Any) -> tuple[Any, bool]:
    """Return the annotation without ``None``, and whether it held ``None``."""
    origin = get_origin(annotation)
    if origin is not types.UnionType and origin is not Union:
        return annotation, False
    members = get_args(annotation)
    if type(None) not in members:
        return annotation, False
    rest = [member for member in members if member is not type(None)]
    return functools.reduce(operator.or_, rest), True


def _has_factory_type(annotation: Any) -> bool:
    if annotation in _FACTORY_TYPES:
        return True
    args = get_args(annotation)
    origin = get_origin(annotation)
    if origin is list or origin is set:
        return len(args) == 1 and _is_factory_item(args[0])
    if origin is dict:
        return len(args) == 2 and args[0] is str and _is_factory_item(args[1])
    return False


def _is_factory_item(item: Any) -> bool:
    # A ``bytes | None``, ``datetime | None``, ``time | None`` or
    # ``timedelta | None`` item builds a spec so that it gets its type's reader.
    # Other optional items stay with Pydantic.
    return item in _FACTORY_TYPES or _split_optional(item)[0] in (
        bytes,
        _dt.datetime,
        _dt.time,
        _dt.timedelta,
    )


def associated_field_message(owner: str, name: str, annotation: str) -> str:
    """Return the error text for a ``field()`` whose annotation names an entity or aggregate in a shape no child field takes."""
    return (
        f"Field `{name}` of `{owner}` is annotated with `{annotation}`, which "
        f"names an entity or an aggregate. A field holds another aggregate only "
        f"by its identifier. Only an aggregate or an entity holds a child "
        f"entity, in a field annotated `list[Child]`, `Child` or "
        f"`Child | None`, written out in the field's own annotation."
    )


def _names_associated_element(annotation: Any) -> bool:
    """Return whether the annotation names an entity or aggregate class.

    The class may stand alone, in a ``list``, ``tuple`` or ``set``, as a ``dict``
    key or value or in a union.
    """
    if isinstance(annotation, type):
        return getattr(annotation, "element_type", None) in _ASSOCIATED_ELEMENTS
    if get_origin(annotation) in (types.UnionType, Union, list, dict, tuple, set):
        return any(_names_associated_element(arg) for arg in get_args(annotation))
    return False


class _NoClassValue:
    """Hide the value a base class holds for a field, so Pydantic reads the annotation.

    A subclass is also a placeholder, and never a plain value of the field.
    """

    __slots__ = ()

    def __get__(self, instance: Any, owner: type | None = None) -> Any:
        raise AttributeError("The field has no value on its class.")


class _PassedOverValue(_NoClassValue):
    """Hide a base's value from Pydantic while it builds ``cls`` or a subclass.

    On a class with its fields built, a read gives the base's value.
    """

    __slots__ = ("cls", "name")

    def __init__(self, cls: type, name: str) -> None:
        self.cls = cls
        self.name = name

    @override
    def __get__(self, instance: Any, owner: type | None = None) -> Any:
        if instance is None and "__pydantic_fields__" in vars(owner):
            return getattr(super(self.cls, owner), self.name)
        return super().__get__(instance, owner)


def _is_descriptor(value: Any) -> bool:
    """Return whether a class attribute declares a field in its own way.

    A Pydantic ``FieldInfo``, a Protean descriptor such as ``_HasMany``, and any
    other object that defines ``__set__`` or ``__set_name__`` count. A function
    defines only ``__get__``, so a function default does not count.
    """
    kind = type(value)
    return (
        isinstance(value, FieldInfo)
        or hasattr(kind, "__set__")
        or hasattr(kind, "__set_name__")
    )


def _spec_from_annotation(
    annotation: Any,
    default: Any,
    default_factory: Callable[[], Any] | None,
    options: Mapping[str, Any] | None = None,
    annotated_auto: bool = False,
    conversion: Conversion | None = None,
) -> FieldSpec:
    """Build the spec an annotation, its default and its declaration options declare.

    ``conversion`` stands for the ``converter`` and ``serializer`` options.
    """
    python_type, accepts_none = _split_optional(annotation)
    none_default = default is None and accepts_none
    if none_default:
        # ``T | None = None`` declares an optional field, so the spec holds no default.
        default = _UNSET
        required = False
    elif accepts_none and options and options.get("init") is False:
        # The class's own methods set the field, so its value starts as ``None``.
        required = False
    elif options and options.get("time_role") is not None:
        # The constructor fills the field when the caller gives no value.
        required = False
    else:
        required = default is _UNSET and default_factory is None
    # The options are checked as on ``field()``, before the spec becomes ``auto``.
    spec = FieldSpec(
        python_type,
        required=required,
        default=default,
        default_factory=default_factory,
        # A ``FieldSpec`` the author writes takes its element type in ``content_type`` too.
        content_type=next(iter(get_args(python_type)), None)
        if get_origin(python_type) is list
        else None,
        conversion=conversion,
        **{
            keyword: value
            for keyword, value in (options or {}).items()
            if keyword not in _CONVERSION_KEYWORDS
        },
    )
    if annotated_auto:
        spec.field_kind = "auto"
    spec._default_is_value = True
    spec._accepts_none = accepts_none
    spec._none_default = none_default
    spec._annotated_auto = annotated_auto
    spec._from_annotation = True
    return spec


def _spec_from_bare_annotation(
    cls: type, name: str, annotation: Any
) -> FieldSpec | None:
    """Return the spec a bare annotation declares, or ``None`` to leave it to Pydantic.

    A plain default leaves the class namespace for the spec.
    """
    namespace = vars(cls)
    # A class the framework builds, such as a fact event, copies each field's
    # annotation from its source element, which already ran its checks.
    if name.startswith("_") or namespace.get(FRAMEWORK_BUILT):
        return None
    default = namespace.get(name, _UNSET)
    if default is not _UNSET and _is_descriptor(default):
        return None
    if not _has_factory_type(_split_optional(annotation)[0]):
        return None
    if default is Ellipsis:
        # Pydantic reads ``name: str = ...`` as a required field.
        default = _UNSET
    return _spec_from_annotation(annotation, default, None)


def _unannotated_declaration_error(
    name: str, declaration: _FieldDeclaration
) -> IncorrectUsageError:
    call = "auto()" if declaration._auto else "field()"
    return IncorrectUsageError(
        f"Field `{name}` is declared with `{call}` and has no type annotation. "
        f"Annotate it with its type, as in `{name}: str = {call}`."
    )


def _spec_from_declaration(
    owner: str, name: str, declaration: _FieldDeclaration, annotation: Any
) -> FieldSpec:
    """Return the spec a ``field()`` or ``auto()`` call and its annotation declare.

    ``owner`` is the name of the class that declares the field.

    Raises:
        IncorrectUsageError: The field has no annotation, its annotation
            names an entity or an aggregate, the default is
            ``None`` and the annotation does not accept ``None``, the field
            takes no ``field()``, an option does not fit the annotated type, a
            bound is a ``bool``, two bounds limit one side, ``pattern`` is
            not a string, does not compile or opens with a global flag, or
            ``choices`` is not a non-empty list. ``transitions`` is set and
            the annotation is not an Enum class. An identifier's annotation
            accepts ``None`` or is not exactly ``str``, ``int`` or
            ``uuid.UUID``, or the identifier has a ``default``.
    """
    if annotation is _UNSET:
        raise _unannotated_declaration_error(name, declaration)
    if name.startswith("_"):
        raise IncorrectUsageError(
            f"`{name}` starts with an underscore, so it is not a field and takes "
            f"no `field()`. Rename it, or assign its value directly."
        )
    python_type, accepts_none = _split_optional(annotation)
    if declaration._auto and accepts_none:
        raise IncorrectUsageError(
            f"Field `{name}` uses `auto()`, so its annotation cannot accept "
            f"`None`. Declare it as `{name}: {_type_name(python_type)} = auto()`."
        )
    if annotation is ClassVar or get_origin(annotation) is ClassVar:
        raise IncorrectUsageError(
            f"`{name}` is a `ClassVar`, so it is not a field and takes no "
            f"`field()`. Assign its value directly."
        )
    if get_origin(python_type) is Annotated:
        raise IncorrectUsageError(
            f"Field `{name}` has an `Annotated[...]` annotation and a `field()` "
            f"call. Annotate it with the plain type, and state its rules in "
            f"`field()`."
        )
    if isinstance(python_type, (FieldSpec, _FieldBase)):
        raise IncorrectUsageError(
            f"Field `{name}` is annotated with a field declaration, "
            f"`{python_type!r}`. Annotate it with its type, as in "
            f"`{name}: str = field()`."
        )
    if _names_associated_element(python_type):
        raise IncorrectUsageError(
            associated_field_message(owner, name, _type_name(annotation))
        )
    _check_identifier_annotation(owner, name, declaration, annotation)
    if declaration.default is None and python_type is annotation:
        raise IncorrectUsageError(
            f"Field `{name}` has the default `None`, and its annotation "
            f"`{_type_name(annotation)}` does not accept `None`. Annotate it as "
            f"`{_type_name(annotation)} | None`."
        )
    _check_time_role_annotation(owner, name, declaration.options, annotation)
    _check_options_fit(owner, name, declaration.options, annotation)
    return _spec_from_annotation(
        annotation,
        declaration.default,
        declaration.default_factory,
        declaration.options,
        annotated_auto=declaration._auto,
        conversion=_declared_conversion(owner, name, declaration.options, python_type),
    )


def _declared_conversion(
    owner: str, name: str, options: Mapping[str, Any], python_type: Any
) -> Conversion | None:
    """Return the conversion the ``converter`` and ``serializer`` options declare, or ``None``.

    Raises:
        IncorrectUsageError: The serializer's return annotation is missing,
            does not evaluate, or is neither a scalar type nor a free-form
            JSON form. A value bound does not fit it.
    """
    if "converter" not in options or "serializer" not in options:
        return None
    serializer = options["serializer"]
    stored_type = read_stored_type(owner, name, serializer)
    bounds = {
        keyword: options[keyword] for keyword in _BOUND_NAMES if keyword in options
    }
    for keyword in bounds:
        allowed = _keyword_misfit(keyword, stored_type)
        if allowed is not None:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{keyword}`, and its "
                f"serializer `{callable_name(serializer)}` returns "
                f"`{_type_name(stored_type)}`. `{keyword}` fits only {allowed}."
            )
    return Conversion(
        python_type,
        options["converter"],
        serializer,
        stored_type,
        _stored_rule(stored_type),
        bounds,
    )


def _stored_rule(stored_type: Any) -> Callable[[Any], Any]:
    """Return the ``stored_rule`` of a conversion to ``stored_type``.

    A ``datetime`` becomes UTC, a ``time`` must be naive, and free-form JSON must
    hold JSON values only. Any other value comes back unchanged.
    """
    if stored_type is _dt.datetime:
        return _utc_datetime
    if stored_type is _dt.time:
        return read_naive_time
    json_check: Any = _free_form_json_validator(stored_type)
    return _unchanged if json_check is None else json_check.func


def _unchanged(value: Any) -> Any:
    return value


# An identifier holds one of these types, compared exactly, so ``bool`` and a
# ``StrEnum`` do not pass as ``int`` and ``str``.
_IDENTIFIER_TYPES = (str, int, UUID)


def _check_identifier_annotation(
    owner: str, name: str, declaration: _FieldDeclaration, annotation: Any
) -> None:
    """Raise when an identifier declared with ``field()`` or ``auto()`` breaks an identifier rule.

    Raises:
        IncorrectUsageError: The annotated type is not exactly ``str``,
            ``int`` or ``uuid.UUID``, the annotation accepts ``None``, or a
            ``field()`` declaration sets a ``default``.
    """
    if not declaration.options.get("identifier"):
        return
    declares = f"Field `{owner}.{name}` is the identifier"
    python_type, accepts_none = _split_optional(annotation)
    # The type check comes first, so the optional error never advises an
    # annotation that the type check refuses.
    if not any(python_type is legal for legal in _IDENTIFIER_TYPES):
        raise IncorrectUsageError(
            f"{declares}, and its annotation is `{_type_name(annotation)}`. "
            f"An identifier is annotated `str`, `int` or `uuid.UUID`."
        )
    if accepts_none:
        raise IncorrectUsageError(
            f"{declares}, and its annotation `{_type_name(python_type)} | None` "
            f"accepts `None`. An identifier cannot be optional. Annotate it as "
            f"`{_type_name(python_type)}`."
        )
    if declaration.default is not _UNSET:
        raise _identifier_default_error(owner, name)


def _identifier_default_error(owner: str, name: str) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Field `{owner}.{name}` is the identifier, and it has a `default`. A "
        f"default gives every object the same identity. Remove the `default`, "
        f"or pass a function that returns a new identity as `default_factory`."
    )


def _check_time_role_annotation(
    owner: str, name: str, options: Mapping[str, Any], annotation: Any
) -> None:
    """Raise when a ``timestamp()`` field is not annotated ``datetime.datetime``.

    Raises:
        IncorrectUsageError: The annotation accepts ``None`` or names another type.
    """
    role = options.get("time_role")
    if role is None:
        return
    python_type, accepts_none = _split_optional(annotation)
    declares = f'Field `{name}` of `{owner}` declares `timestamp(on="{role}")`'
    if accepts_none:
        raise IncorrectUsageError(
            f"{declares}, and its annotation `{_type_name(annotation)}` accepts "
            f"`None`. Outside event sourcing a time role always holds a value. "
            f"Annotate it as `datetime.datetime`."
        )
    if python_type is _dt.datetime:
        return
    if python_type is _dt.date and role == "create":
        advice = (
            "The date of an instant depends on a time zone. Declare the field "
            "with `field(default_factory=...)`, whose function reads the "
            "domain clock (`domain.clock`) and converts the time in a named zone."
        )
    elif python_type is _dt.date:
        advice = (
            "The date of an instant depends on a time zone. Declare a "
            "`datetime` field, and derive the date in the zone a reader needs."
        )
    else:
        advice = "Annotate it as `datetime.datetime`."
    raise IncorrectUsageError(
        f"{declares}, and its annotation is `{_type_name(annotation)}`. A time "
        f"role fits only `datetime.datetime`. {advice}"
    )


def refuse_field_call_on_descriptor(name: str, descriptor: Any, value: Any) -> None:
    """Raise when a field declares a descriptor in its annotation and calls ``field()``.

    Raises:
        IncorrectUsageError: ``value`` is a ``field()`` declaration.
    """
    if isinstance(value, _FieldDeclaration):
        raise IncorrectUsageError(
            f"Field `{name}` is annotated with a field declaration, "
            f"`{type(descriptor).__name__}(...)`, and has a `field()` call. "
            f"Declare it as `{name} = {type(descriptor).__name__}(...)`."
        )


def _type_name(annotation: Any) -> str:
    if isinstance(annotation, type):
        return annotation.__name__
    return repr(annotation).replace("typing.", "")


def _specs_from_namespace(
    cls: type, annotations: Mapping[str, Any], built: Mapping[str, FieldSpec]
) -> tuple[dict[str, FieldSpec], dict[str, _FieldDeclaration]]:
    """Return the specs that class attributes declare, as ``FieldSpec`` or ``field()``.

    A name in ``built`` already has its spec, which it keeps. A ``field()``
    declaration whose annotation does not resolve yet builds no spec, and comes
    back in the second mapping.
    """
    specs: dict[str, FieldSpec] = dict(built)
    deferred: dict[str, _FieldDeclaration] = {}
    for name, value in vars(cls).items():
        if name in built:
            continue
        if isinstance(value, FieldSpec):
            specs[name] = value
        elif isinstance(value, _FieldDeclaration):
            annotation = annotations.get(name, _UNSET)
            if (
                annotation is _UNRESOLVED or _waits_for_child(cls, annotation, value)
            ) and not name.startswith("_"):
                deferred[name] = value
                continue
            specs[name] = _spec_from_declaration(cls.__name__, name, value, annotation)
    return specs, deferred


def _defer_declarations(
    cls: type,
    deferred: Mapping[str, _FieldDeclaration],
    replaced: Mapping[str, _FieldDeclaration],
) -> None:
    """Keep each deferred ``field()`` declaration on ``cls`` for ``Domain.init()``.

    Pydantic gets the declaration's default in its place, and the field stays
    incomplete until its annotation resolves. ``replaced`` holds the inherited
    declarations that take another default on ``cls``.
    """
    for name, declaration in deferred.items():
        if declaration.default_factory is not None:
            setattr(
                cls, name, PydanticField(default_factory=declaration.default_factory)
            )
        elif declaration.default is not _UNSET:
            setattr(cls, name, PydanticField(default=declaration.default))
        else:
            delattr(cls, name)
    inherited = _inherited_deferred_fields(cls)
    if deferred or inherited:
        setattr(cls, DEFERRED_FIELDS, {**inherited, **replaced, **deferred})


def _inherited_deferred_fields(cls: type) -> dict[str, _FieldDeclaration]:
    """Return the deferred ``field()`` declarations ``cls`` inherits and does not annotate again.

    The base that gives ``cls`` its field decides whether the field is still
    deferred.
    """
    inherited: dict[str, _FieldDeclaration] = {}
    own_annots = inspect.get_annotations(cls)
    names = dict.fromkeys(
        name for base in cls.__mro__[1:] for name in deferred_fields(base)
    )
    for name in names:
        if name in own_annots:
            continue
        source = _inherited_field_source(cls, name)
        if source is not None and name in deferred_fields(source):
            inherited[name] = deferred_fields(source)[name]
    return inherited


def _inherited_field_source(cls: type, name: str) -> type | None:
    """Return the base that gives ``cls`` the field ``name``, which ``cls`` does not annotate.

    As in Pydantic, a field with no value on a class in the MRO is a copy of the
    field of a direct base. Any other field is built from the nearest annotation.
    """
    holder = next((base for base in cls.__mro__ if name in vars(base)), None)
    # Pydantic skips a deprecated method of ``BaseModel``, such as ``schema``.
    if (
        holder in (None, BaseModel)
        or isinstance(vars(holder)[name], _NoClassValue)
        or getattr(cls, name, _UNSET) is _UNSET
    ):
        for base in cls.__bases__:
            if name in getattr(base, "__pydantic_fields__", {}):
                return base
    return next(
        (base for base in cls.__mro__[1:] if name in inspect.get_annotations(base)),
        None,
    )


def deferred_fields(cls: type) -> Mapping[str, Any]:
    """Return the ``field()`` declarations of ``cls`` whose annotation has not resolved yet."""
    deferred: Mapping[str, Any] = vars(cls).get(DEFERRED_FIELDS, {})
    return deferred


def build_deferred_field(cls: type, name: str, annotation: Any) -> FieldSpec:
    """Build the spec of the deferred ``field()`` declaration ``name`` of ``cls``.

    ``annotation`` is the field's resolved annotation. The spec replaces the
    field's annotation, its Pydantic field and its entry in
    ``__protean_field_meta__``, and the declaration leaves the deferred
    fields. The caller rebuilds the model.

    Raises:
        IncorrectUsageError: The annotation is not a legal field type, or
            the declaration or its default fails a check that
            ``resolve_fieldspecs`` runs on a ``field()`` call.
    """
    owner = cls.__name__
    check_element_reference(owner, getattr(cls, "element_type", None), name, annotation)
    declaration = vars(cls)[DEFERRED_FIELDS][name]
    check_annotation(owner, name, annotation, declaration.options)
    spec = _spec_from_declaration(owner, name, declaration, annotation)
    _check_resolved_spec(
        cls, name, spec, annotation, allow_mutable=declaration.copies_default
    )
    _install_spec(cls, name, spec, spec.resolve_annotated())
    return spec


def _check_resolved_spec(
    cls: type, name: str, spec: FieldSpec, annotation: Any, *, allow_mutable: bool
) -> None:
    """Run the checks that ``resolve_fieldspecs`` runs on a spec, for one that ``Domain.init()`` builds."""
    owner = cls.__name__
    _check_transition_states(owner, name, spec)
    _check_counts(owner, name, spec)
    _check_decimal_digits(owner, name, spec)
    _check_choice_types(owner, name, spec)
    _check_error_messages(owner, name, spec)
    _check_spec_default(cls, name, spec, annotation, allow_mutable=allow_mutable)
    _check_frozen_init_false(owner, name, spec)
    _check_init_false(owner, name, spec)
    _refuse_deferred_immutable_options(cls, name, spec)


def _install_spec(cls: type, name: str, spec: FieldSpec, resolved: Any) -> None:
    """Give the field ``name`` of ``cls`` its ``spec`` and the Pydantic field that ``resolved`` declares."""
    if name in deferred_fields(cls):
        del vars(cls)[DEFERRED_FIELDS][name]
    cls.__annotations__[name] = resolved
    pydantic_fields = getattr(cls, "__pydantic_fields__", None)
    if pydantic_fields is not None:
        pydantic_fields[name] = FieldInfo.from_annotation(resolved)
    existing: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    setattr(cls, "__protean_field_meta__", {**existing, name: spec})
    mark_built_at_init(cls, name)


def mark_built_at_init(cls: type, name: str) -> None:
    """Record that ``Domain.init()`` built the field ``name`` of ``cls``, so ``waits_for_rebuild(cls)`` is true until Pydantic rebuilds the model."""
    if hasattr(cls, "__pydantic_fields__"):
        # A later ``Domain.init()`` rebuilds the class when this one raises first.
        setattr(cls, "__pydantic_complete__", False)
        # Pydantic reuses a stored schema when it rebuilds an incomplete class.
        if "__pydantic_core_schema__" in vars(cls):
            delattr(cls, "__pydantic_core_schema__")
    setattr(cls, _BUILT_AT_INIT, _built_at_init(cls) | {name})


def _built_at_init(cls: type) -> frozenset[str]:
    built: frozenset[str] = vars(cls).get(_BUILT_AT_INIT, frozenset())
    return built


def waits_for_rebuild(cls: type[BaseModel]) -> bool:
    """Return whether ``Domain.init()`` built a field of ``cls`` and Pydantic has not rebuilt the model since."""
    return bool(_built_at_init(cls)) and not cls.__pydantic_complete__


def built_identifier_at_init(cls: type) -> bool:
    """Return whether ``Domain.init()`` built the spec of an identifier of ``cls``."""
    specs: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    return any(name in specs and specs[name].identifier for name in _built_at_init(cls))


def _holds_type_statement(annotation: Any) -> bool:
    """Return whether ``annotation`` holds a ``type`` statement in any position, ``Annotated`` metadata included."""
    if isinstance(annotation, list):
        # ``Callable[[A, B], C]`` keeps its parameter types in a list.
        return any(map(_holds_type_statement, annotation))
    if isinstance(annotation, TypeAliasType):
        return True
    if isinstance(get_origin(annotation), TypeAliasType):
        return True
    return any(map(_holds_type_statement, get_args(annotation)))


def add_late_value_checks(cls: type[BaseModel], namespace: Mapping[str, Any]) -> bool:
    """Add the checks of a ``time`` and a ``timedelta`` to the fields of ``cls`` whose type did not resolve at class creation.

    The type is a plain annotation, or the item type of a list field. A type that
    still does not resolve in ``namespace`` is left as it is. The caller rebuilds
    the model when the function returns ``True``, which means that a field got
    the check in this call, or in an earlier call with no rebuild after it.

    Raises:
        IncorrectUsageError: The default of a plain annotation, or a plain value
            that replaces the default of an inherited list field, fails the
            field's validation. No field of ``cls`` gets the check. The
            function does not validate the default of a field with a ``before``,
            ``wrap`` or ``plain`` Pydantic validator.
    """
    reader = _NamespaceReader(namespace)
    checked: dict[str, FieldInfo] = {}
    for name, info in cls.__pydantic_fields__.items():
        if validator_that_applies(info, read_naive_time) or validator_that_applies(
            info, refuse_ambiguous_timedelta
        ):
            continue
        late_check = _late_value_check(info)
        if late_check is None and not _is_unresolved_field(cls, name):
            continue
        annotation = _resolve_strings(info.annotation, reader)
        read = _naive_time_reader(annotation) or _timedelta_reader(annotation)
        if read is None:
            continue
        if late_check is None:
            checked[name] = _value_checked_field(cls, name, info, annotation, read)
        else:
            checked[name] = _value_checked_list(
                cls, name, info, annotation, read, late_check
            )
    validator = vars(cls).get("__pydantic_validator__")
    if checked:
        cls.__pydantic_fields__.update(checked)
        setattr(cls, _UNCHECKED_VALIDATOR, validator)
    # An error in another class can end ``Domain.init()`` before the rebuild, and
    # the model then still has the validator that lacks the check.
    return validator is not None and vars(cls).get(_UNCHECKED_VALIDATOR) is validator


def _late_value_check(info: FieldInfo) -> _LateValueCheck | None:
    # On some Pydantic versions, a field with a replaced default also holds the
    # base's marker, after its own.
    return next(
        (item for item in info.metadata if isinstance(item, _LateValueCheck)), None
    )


def _value_checked_list(
    cls: type[BaseModel],
    name: str,
    info: FieldInfo,
    annotation: Any,
    read: Callable[[Any], Any],
    late_check: _LateValueCheck,
) -> FieldInfo:
    """Return a copy of ``info`` with the check in place of its ``_LateValueCheck``."""
    metadata = [
        BeforeValidator(read) if item is late_check else item
        for item in info.metadata
        if item is late_check or not isinstance(item, _LateValueCheck)
    ]
    if late_check.replaced_default is not _UNSET:
        _check_late_default(
            cls,
            name,
            late_check.replaced_default,
            Annotated[annotation, *metadata],
            _type_name(annotation),
        )
    # A ``FieldInfo`` built from the annotation loses the options of the list field,
    # such as its description and default factory.
    checked_info = copy.copy(info)
    checked_info.annotation = annotation
    # A subclass's ``FieldInfo`` can share the metadata list.
    checked_info.metadata = metadata
    # Pydantic builds an incomplete field again from its first annotation, which
    # has no check.
    checked_info._complete = True
    return checked_info


def _value_checked_field(
    cls: type[BaseModel],
    name: str,
    info: FieldInfo,
    annotation: Any,
    read: Callable[[Any], Any],
) -> FieldInfo:
    default = info.default
    # The metadata holds the floor of 1 item of a required collection.
    checked: Any = Annotated[annotation, *info.metadata, BeforeValidator(read)]
    if default is PydanticUndefined:
        return FieldInfo.from_annotation(checked)
    _check_late_default(cls, name, default, checked, _type_name(annotation))
    return FieldInfo.from_annotated_attribute(checked, default)


def _check_late_default(
    cls: type[BaseModel], name: str, default: Any, checked: Any, type_name: str
) -> None:
    declared = _DeclaredDefault(name, default, checked, type_name)
    _check_default(
        _skip_type_check(declared, _fields_with_input_validators(cls)),
        cls.model_config,
        # Class creation refused a mutable default in the class body. Each instance
        # copies one that comes from a base.
        allow_mutable=True,
    )


def _is_unresolved_field(cls: type, name: str) -> bool:
    """Return whether the annotation that declares the field ``name`` of ``cls``, on an element class, did not resolve at class creation."""
    source: type | None = cls
    while source is not None and name not in inspect.get_annotations(source):
        source = _inherited_field_source(source, name)
    return source is not None and name in vars(source).get(_UNRESOLVED_FIELDS, ())


def _specs_from_annotations(
    cls: type,
    annotations: Mapping[str, Any],
    assigned: Mapping[str, FieldSpec],
) -> tuple[dict[str, FieldSpec], list[str]]:
    """Return the specs the annotations declare, and the names whose plain default the specs took.

    A name that a class attribute already declares keeps that spec.
    """
    specs: dict[str, FieldSpec] = {}
    plain_defaults: list[str] = []
    for name, annotation in annotations.items():
        spec = _spec_from_own_annotation(cls, name, annotation, assigned)
        if spec is None:
            continue
        specs[name] = spec
        if spec is not annotation and name in vars(cls):
            plain_defaults.append(name)
    return specs, plain_defaults


def _spec_from_own_annotation(
    cls: type, name: str, annotation: Any, assigned: Mapping[str, FieldSpec]
) -> FieldSpec | None:
    """Return the spec one evaluated annotation declares, or ``None`` when it declares none."""
    if isinstance(annotation, FieldSpec):
        if name not in assigned:
            return annotation
        warnings.warn(
            f"Field '{name}' declared in both assignment and annotation "
            f"style. Using assignment style.",
            stacklevel=4,
        )
        return None
    if name in assigned or annotation is _UNRESOLVED:
        return None
    return _spec_from_bare_annotation(cls, name, annotation)


# The ``field()`` options that describe one field, so a shared type refuses
# them. A declaration function that can sit inside ``Annotated[...]`` adds its
# name here too.
_SHARED_TYPE_REFUSED_OPTIONS = (
    "identifier",
    "unique",
    "transitions",
    "frozen",
    "init",
    "renamed_from",
    "deprecated",
    "default",
    "default_factory",
    "via",
)

# A shared type and the field's own ``field()`` combine these options. Any
# other option set in both raises.
_COMBINED_OPTIONS = ("validators", "error_messages")


class _SharedLevel(NamedTuple):
    """One shared type in a chain: its ``type`` statement and its ``field()``, if any."""

    alias: TypeAliasType
    declaration: _FieldDeclaration | None

    @property
    def name(self) -> str:
        return self.alias.__name__

    def own_options(self) -> dict[str, Any]:
        return {} if self.declaration is None else self.declaration.options


class _SharedUse(NamedTuple):
    """The shared types a field annotation uses, innermost first.

    ``levels`` are the field's own shared types. ``item_levels`` are those of
    each item of a ``list``, a ``set`` or a ``dict`` value, whose type is
    ``item``. ``written`` is the annotation before the expansion.
    """

    levels: tuple[_SharedLevel, ...]
    item_levels: tuple[_SharedLevel, ...]
    item: Any
    written: Any

    def option_names(self) -> set[str]:
        """Return the options the field's own shared types set."""
        return {key for level in self.levels for key in level.own_options()}

    def item_option_names(self) -> set[str]:
        """Return the options the shared types of each item set."""
        return {key for level in self.item_levels for key in level.own_options()}

    def declares_options(self) -> bool:
        return any(
            level.declaration is not None for level in (*self.levels, *self.item_levels)
        )


def _expand_shared_types(
    cls: type, evaluated: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, _SharedUse]]:
    """Return the annotations with each shared type replaced by its base type, and the shared types each field uses.

    Raises:
        IncorrectUsageError: An annotation holds ``Annotated[...]`` with a
            ``field()`` outside the whole value of a ``type`` statement, a
            shared type holds more than one ``field()``, refers to itself, or
            has a value that raises when it is read.
    """
    expanded = dict(evaluated)
    uses: dict[str, _SharedUse] = {}
    for name, annotation in evaluated.items():
        if name.startswith("_") or annotation is _UNRESOLVED:
            continue
        if isinstance(annotation, (str, FieldSpec, _FieldBase)):
            continue
        field_type, use = _expand_field_type(cls.__name__, name, annotation)
        if use is not None:
            expanded[name] = field_type
            uses[name] = use
    return expanded, uses


def _expand_field_type(
    owner: str, name: str, annotation: Any
) -> tuple[Any, _SharedUse | None]:
    base, optional = _split_optional(annotation)
    base, levels = _expand_position(owner, name, base, ())
    base, item, item_levels = _expand_items(owner, name, base)
    if not levels and not item_levels:
        return annotation, None
    if optional:
        # ``type Name = "Address"`` has a string as its value, and a string has no ``|``.
        base = (ForwardRef(base) if isinstance(base, str) else base) | None
    return base, _SharedUse(levels, item_levels, item, annotation)


def _names_quoted_in(use: _SharedUse) -> tuple[QuotedName, ...]:
    return quoted_names(level.alias for level in (*use.levels, *use.item_levels))


def _check_quoted_names(cls: type, uses: Mapping[str, _SharedUse]) -> None:
    """Store the names quoted in the shared types of each field of ``cls``, and refuse a name that means two classes.

    The names of the function that defines ``cls`` are read at ``Domain.init()``.

    Raises:
        IncorrectUsageError: As ``settle_names`` raises.
    """
    if _is_framework_class(cls):
        return
    declared = [
        *inspect.get_annotations(cls),
        *(
            name
            for name, value in vars(cls).items()
            if isinstance(value, (FieldSpec, _FieldBase))
        ),
    ]
    quoted: dict[str, tuple[QuotedName, ...]] = dict.fromkeys(declared, ())
    for name, use in uses.items():
        # A field declaration gives the field its type, and its own checks read the
        # annotation beside it.
        if not isinstance(vars(cls).get(name), (FieldSpec, _FieldBase)):
            quoted[name] = _names_quoted_in(use)
    # ``Domain.close()`` puts back only the attributes that the class had before its
    # registration, so a class with no quoted name has the attribute too.
    setattr(cls, _QUOTED_NAMES, quoted)
    for name, names in quoted.items():
        if names:
            scopes = [class_scope(held) for held in _declarers(cls, name)]
            settle_names(cls.__name__, name, names, scopes)


def class_scope(
    cls: type, enclosing: Mapping[str, Any] | None = None, hidden: Iterable[str] = ()
) -> NameScope:
    """Return the scope of ``cls``, without the names in its body that it declares as fields or that ``hidden`` holds."""
    fields = {
        name
        for name in inspect.get_annotations(cls)
        if _declares_field(cls, name, enclosing)
    }
    return scope_of(cls, {*fields, *hidden}, enclosing)


def _declarers(cls: type, name: str) -> list[type]:
    """Return ``cls``, and the plain mixin whose ``field()`` gives ``cls`` the field ``name``."""
    mixin = vars(cls).get(_DECLARING_MIXINS, {}).get(name)
    return [cls] if mixin is None else [cls, mixin]


def _quoted_names_source(cls: type, name: str) -> type | None:
    """Return the element class that declares the field ``name`` of ``cls``, or ``None`` when no element does."""
    source: type | None = cls
    while source is not None and name not in vars(source).get(_QUOTED_NAMES, {}):
        source = _base_of_field(source, name) if issubclass(source, Element) else None
    return source


def settle_shared_names(
    cls: type, name: str, registered: Mapping[str, type]
) -> dict[str, type]:
    """Return what ``settle_names`` returns for the names quoted in the shared types of the field ``name``.

    The result is empty when no element class declares the field. ``registered``
    holds the registered elements by name.

    Raises:
        IncorrectUsageError: As ``settle_names`` raises. The function that defines
            the class counts too. ``registered`` counts only while the field still
            quotes a name. For an inherited field, ``cls`` counts while the field
            still quotes a name. So does ``cls``, or a class between it and the
            class that declares the field, when the field holds a class that it
            binds to the name.
    """
    source = _quoted_names_source(cls, name)
    if source is None:
        return {}
    annotation = getattr(cls, "__pydantic_fields__")[name].annotation
    return _settle_declared_names(
        cls, name, source, vars(source)[_QUOTED_NAMES][name], registered, annotation
    )


def _settle_declared_names(
    cls: type,
    name: str,
    source: type,
    quoted: tuple[QuotedName, ...],
    registered: Mapping[str, type],
    annotation: Any,
) -> dict[str, type]:
    if not quoted:
        return {}
    unresolved = bool(quoted_texts(annotation))
    classes = _declarers(source, name)
    # Pydantic looks an unresolved name of an inherited field up for each subclass it
    # creates, and ``Domain.init()`` looks it up for ``cls``.
    classes.extend(
        held
        for held in cls.__mro__[: cls.__mro__.index(source)]
        if (held is cls and unresolved) or _gives_class(held, quoted, annotation)
    )
    scopes = [class_scope(held, enclosing_names(held)) for held in classes]
    return settle_names(
        cls.__name__, name, quoted, scopes, registered if unresolved else None
    )


def _gives_class(cls: type, quoted: tuple[QuotedName, ...], annotation: Any) -> bool:
    """Return whether ``cls`` binds one of the quoted names to the value type of the resolved ``annotation``."""
    held = _value_type(annotation)
    scope = class_scope(cls, enclosing_names(cls))
    return any(
        item.name in place and place[item.name] is held
        for item in quoted
        for place in (*scope.names, scope.enclosing)
    )


def _value_type(annotation: Any) -> Any:
    """Return the type of the value, or of each item of a ``list``, a ``set`` or a ``dict`` value, without ``None``."""
    base, _ = _split_optional(annotation)
    origin = get_origin(base)
    if origin is Annotated:
        return _value_type(get_args(base)[0])
    if origin in (list, set, dict):
        # A legal dict key is ``str``, so a quoted name there names no other class.
        return _value_type(get_args(base)[-1])
    return base


def enclosing_names(cls: type) -> Mapping[str, Any]:
    """Return the names of the function that defines ``cls``, or none at module level and for a class that is no Pydantic model."""
    # Pydantic stores the namespace with each class behind a weak reference.
    held = vars(cls).get("__pydantic_parent_namespace__")
    return unpack_lenient_weakvaluedict(held) or {}


def install_settled_annotation(cls: type, name: str, annotation: Any) -> None:
    """Give the plain field ``name`` of ``cls`` its resolved ``annotation``.

    The caller rebuilds the model.
    """
    fields = getattr(cls, "__pydantic_fields__")
    info = copy.copy(fields[name])
    info.annotation = annotation
    # Pydantic evaluates an incomplete field again from its first annotation.
    info._complete = True
    fields[name] = info
    mark_built_at_init(cls, name)


def _expand_items(
    owner: str, name: str, annotation: Any
) -> tuple[Any, Any, tuple[_SharedLevel, ...]]:
    """Expand the shared type of each item of a ``list``, a ``set`` or a ``dict`` value.

    A dict key keeps its type, so the legal-type check refuses a shared type
    there.
    """
    origin = get_origin(annotation)
    args = get_args(annotation)
    if (origin is list or origin is set) and len(args) == 1:
        item, levels = _expand_position(owner, name, args[0], ())
        return (origin[item] if levels else annotation), item, levels
    if origin is dict and len(args) == 2:
        _refuse_misplaced_field(owner, name, args[0])
        item, levels = _expand_position(owner, name, args[1], ())
        rebuilt = origin[args[0], item] if levels else annotation
        return rebuilt, item, levels
    return annotation, None, ()


def _expand_position(
    owner: str, name: str, annotation: Any, seen: tuple[TypeAliasType, ...]
) -> tuple[Any, tuple[_SharedLevel, ...]]:
    """Return the type at one position with its shared type expanded, and the shared types, innermost first.

    A generic ``type`` statement stays as written, so the legal-type check
    refuses it.
    """
    if isinstance(annotation, TypeAliasType) and not annotation.__type_params__:
        return _expand_alias(owner, name, annotation, seen)
    _refuse_misplaced_field(owner, name, annotation)
    return annotation, ()


def _expand_alias(
    owner: str, name: str, alias: TypeAliasType, seen: tuple[TypeAliasType, ...]
) -> tuple[Any, tuple[_SharedLevel, ...]]:
    if alias in seen:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` uses the shared type `{alias.__name__}`, "
            f"which is built from itself. Build a shared type from a type or "
            f"another shared type."
        )
    try:
        value = alias.__value__
    except Exception as exc:  # The value is user code, which can raise any error.
        advice = (
            " Import or declare the type before the class that uses it."
            if isinstance(exc, NameError)
            else ""
        )
        raise IncorrectUsageError(
            f"The value of the shared type `{alias.__name__}`, used by field "
            f"`{name}` of `{owner}`, raises `{type(exc).__name__}`: {exc}.{advice}"
        ) from exc
    declaration = None
    if get_origin(value) is Annotated:
        base, *metadata = get_args(value)
        declarations = [m for m in metadata if isinstance(m, _FieldDeclaration)]
        if len(declarations) > 1:
            raise IncorrectUsageError(
                f"The shared type `{alias.__name__}`, used by field `{name}` of "
                f"`{owner}`, holds {len(declarations)} `field()` calls. Declare "
                f"its options in one `field()`."
            )
        if declarations:
            declaration = declarations[0]
            rest = [m for m in metadata if not isinstance(m, _FieldDeclaration)]
            # Other metadata stays, so the legal-type check refuses it.
            value = Annotated[(base, *rest)] if rest else base
    value, inner = _expand_position(owner, name, value, (*seen, alias))
    return value, (*inner, _SharedLevel(alias, declaration))


def _refuse_misplaced_field(owner: str, name: str, annotation: Any) -> None:
    """Raise when ``Annotated[...]`` holds a ``field()`` outside the whole value of a ``type`` statement.

    A shared type is not searched, since its own expansion checks it.
    """
    if isinstance(annotation, TypeAliasType):
        return
    if get_origin(annotation) is Annotated:
        declarations = [
            m for m in annotation.__metadata__ if isinstance(m, _FieldDeclaration)
        ]
        if any(declaration._auto for declaration in declarations):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` is annotated with "
                f"`{_type_name(annotation)}`, which holds `auto()`. Declare "
                "`auto()` on the field, not inside `Annotated[...]`."
            )
        if declarations:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` is annotated with "
                f"`{_type_name(annotation)}`, which holds a `field()` call in "
                f"`Annotated[...]`. Annotate the field with the plain type and "
                f"write `= field(...)` after it, or declare a shared type with a "
                f"`type` statement, as in `type Email = Annotated[str, "
                f"field(max_length=254)]`."
            )
    for arg in get_args(annotation):
        _refuse_misplaced_field(owner, name, arg)


def _merge_shared_options(
    owner: str,
    name: str,
    levels: Sequence[_SharedLevel],
    own: Mapping[str, Any],
    own_passed: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Return the options of each shared type, innermost first, combined with the field's own.

    ``validators`` add up in that order. ``error_messages`` merge key by key,
    and the outer text wins.

    Raises:
        IncorrectUsageError: A shared type sets an option that describes one
            field, or two of the levels or the field's own ``field()`` set the
            same option.
    """
    merged: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for level in levels:
        if level.declaration is not None:
            _refuse_field_options(owner, name, level.name, level.declaration)
            _combine_options(
                owner,
                name,
                merged,
                sources,
                level.declaration.options,
                level.name,
                level.declaration.passed,
            )
    _combine_options(owner, name, merged, sources, own, None, own_passed)
    return merged


def _refuse_field_options(
    owner: str, name: str, shared: str, declaration: _FieldDeclaration
) -> None:
    if declaration._auto:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` uses the shared type `{shared}`, "
            "which holds `auto()` in `Annotated[...]`. Declare `auto()` on "
            "the field, not inside the shared type."
        )
    role = declaration.options.get("time_role")
    if role is not None:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` uses the shared type `{shared}`, "
            f'whose `Annotated[...]` holds `timestamp(on="{role}")`. A time '
            f"role describes one field, so declare it in the field's own "
            f'`= timestamp(on="{role}")`.'
        )
    refused = [
        key
        for key in _SHARED_TYPE_REFUSED_OPTIONS
        if key in declaration.passed or key in declaration.options
    ]
    if refused:
        option = refused[0]
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` uses the shared type `{shared}`, "
            f"whose `field()` sets `{option}`. `{option}` describes one field, so "
            f"set it in the field's own `field()`."
        )


def _combine_options(
    owner: str,
    name: str,
    merged: dict[str, Any],
    sources: dict[str, str],
    options: Mapping[str, Any],
    source: str | None,
    passed: frozenset[str] = frozenset(),
) -> None:
    """Add one level's options to ``merged``. ``source`` is a shared type's name, or ``None`` for the field's own ``field()``."""
    for key, value in options.items():
        if key in sources and key not in _COMBINED_OPTIONS:
            raise _option_conflict(owner, name, key, sources[key], source)
        if key == "validators":
            merged[key] = [*merged.get(key, ()), *value]
        elif key == "error_messages" and isinstance(value, dict):
            earlier = merged.get(key, {})
            # A malformed earlier value stays, so the field's check refuses it.
            merged[key] = {**earlier, **value} if isinstance(earlier, dict) else earlier
        else:
            merged[key] = value
        sources.setdefault(key, source or "")
    _record_passed_only_options(owner, name, sources, options, source, passed)


def _record_passed_only_options(
    owner: str,
    name: str,
    sources: dict[str, str],
    options: Mapping[str, Any],
    source: str | None,
    passed: frozenset[str],
) -> None:
    """Record keywords whose values normalization dropped, and refuse duplicates."""
    # An explicitly passed default, such as ``description=""``, still counts as
    # setting the option.
    for key in sorted(passed - options.keys()):
        if key in sources and key not in _COMBINED_OPTIONS:
            raise _option_conflict(owner, name, key, sources[key], source)
        sources.setdefault(key, source or "")


def _option_conflict(
    owner: str, name: str, key: str, earlier: str, source: str | None
) -> IncorrectUsageError:
    if source is None:
        return IncorrectUsageError(
            f"Field `{name}` of `{owner}` sets `{key}` in its own `field()`, and "
            f"its shared type `{earlier}` sets `{key}` too. Set `{key}` in one "
            f"place."
        )
    return IncorrectUsageError(
        f"Field `{name}` of `{owner}` uses the shared type `{source}`, and both "
        f"`{source}` and the shared type `{earlier}` it is built from set "
        f"`{key}`. Set `{key}` in one of them."
    )


def _specs_from_shared_types(
    cls: type, annotations: Mapping[str, Any], uses: Mapping[str, _SharedUse]
) -> dict[str, FieldSpec]:
    """Return the spec of each field that uses a shared type and takes a ``FieldSpec``.

    An embedded element and a ``FieldSpec`` used with an optionless shared type
    keep their existing declaration paths. A plain default becomes the spec's default.

    Raises:
        IncorrectUsageError: A field declared with a ``FieldSpec`` such as
            ``FieldSpec(str)`` uses a shared type that holds a ``field()`` call.
    """
    specs: dict[str, FieldSpec] = {}
    namespace = vars(cls)
    for name, use in uses.items():
        value = namespace.get(name, _UNSET)
        if (
            not isinstance(value, _FieldDeclaration)
            and not use.declares_options()
            and (
                isinstance(value, (FieldSpec, _FieldBase))
                or _names_associated_element(annotations[name])
            )
        ):
            continue
        if isinstance(value, (FieldSpec, _FieldBase)):
            raise IncorrectUsageError(
                f"Field `{name}` of `{cls.__name__}` uses the shared type "
                f"`{(use.levels or use.item_levels)[-1].name}` and is declared "
                f"with `{value!r}`. Declare it with `= field(...)`."
            )
        if value is not _UNSET and _is_descriptor(value):
            continue
        specs[name] = _spec_from_shared_use(
            cls.__name__, name, use, value, annotations[name]
        )
    return specs


def _spec_from_shared_use(
    owner: str, name: str, use: _SharedUse, value: Any, annotation: Any
) -> FieldSpec:
    if isinstance(value, _FieldDeclaration):
        own, default, factory = value.options, value.default, value.default_factory
        own_passed = value.passed
    else:
        # ``= ...`` declares no default, as it does for Pydantic.
        default = _UNSET if value is Ellipsis else value
        own, factory = {}, None
        own_passed = frozenset()
    options = _merge_shared_options(owner, name, use.levels, own, own_passed)
    declaration = _FieldDeclaration(default, factory, options)
    declaration._auto = isinstance(value, _FieldDeclaration) and value._auto
    spec = _spec_from_declaration(owner, name, declaration, annotation)
    item_spec = _item_spec_from_shared_use(owner, name, use)
    if item_spec is not None:
        _check_counts(owner, name, item_spec)
        _check_decimal_digits(owner, name, item_spec)
        _check_choice_types(owner, name, item_spec)
        _check_error_messages(owner, name, item_spec)
        spec._item_spec = item_spec
    return spec


def _item_spec_from_shared_use(
    owner: str, name: str, use: _SharedUse
) -> FieldSpec | None:
    """Return the spec of each item, or ``None`` when no shared type of the item holds a ``field()``."""
    if all(level.declaration is None for level in use.item_levels):
        return None
    options = _merge_shared_options(owner, name, use.item_levels, {})
    return _spec_from_declaration(
        owner, name, _FieldDeclaration(_UNSET, None, options), use.item
    )


def _name_shared_types(
    cls: type, field_meta: Mapping[str, FieldSpec], uses: Mapping[str, _SharedUse]
) -> None:
    """Record on each field's spec the shared type it uses, its item's shared type and the options of its own ``field()``."""
    namespace = vars(cls)
    for name, use in uses.items():
        spec = field_meta.get(name)
        value = namespace.get(name)
        if spec is None or isinstance(value, FieldSpec):
            continue
        _name_shared_type(spec, use, value)


def _name_shared_type(spec: FieldSpec, use: _SharedUse, value: Any) -> None:
    if isinstance(value, _FieldDeclaration):
        spec._own_options = value.options
    if use.levels:
        spec.shared_type = use.levels[-1].name
        spec._shared_alias = use.levels[-1].alias
    if use.item_levels:
        spec.content_shared_type = use.item_levels[-1].name
        spec._content_shared_alias = use.item_levels[-1].alias


class _LateDeclaration(NamedTuple):
    """What a class body declares for a field whose annotation holds a name that did not resolve.

    ``value`` is the class attribute, or ``_UNSET``. ``module_owner`` is the class
    whose module holds the names in ``annotation``: the class itself, or the plain
    mixin that gave it the ``field()``.
    """

    annotation: Any
    value: Any
    module_owner: type


def _late_declarations(cls: type) -> Mapping[str, _LateDeclaration]:
    declarations: Mapping[str, _LateDeclaration] = vars(cls).get(_LATE_DECLARATIONS, {})
    return declarations


def _waits_for_init(cls: type, name: str) -> bool:
    """Return whether the field ``name`` of ``cls`` has yet to get its spec from ``Domain.init()``."""
    return name in vars(cls).get(_WAITING_FIELDS, ()) and name not in _built_at_init(
        cls
    )


def _base_of_field(cls: type, name: str) -> type | None:
    """Return the class that gives ``cls`` the field ``name``, which ``cls`` does not declare."""
    if replaces_only_default(cls, name):
        return inherited_field_bases(cls.__bases__).get(name)
    return _inherited_field_source(cls, name)


def _late_declarer(cls: type, name: str) -> type:
    """Return the class whose body declares the waiting field ``name`` of ``cls``."""
    while name not in _late_declarations(cls):
        base = _base_of_field(cls, name)
        assert base is not None, f"no base of `{cls.__name__}` has the field `{name}`"
        cls = base
    return cls


def late_shared_annotations(
    cls: type[BaseModel], namespace_of: Callable[[type, type], Mapping[str, Any]]
) -> dict[str, Any]:
    """Return the annotation of each field of ``cls`` that waits for ``Domain.init()`` and holds a ``type`` statement.

    The annotation is the one written in the class body, evaluated in
    ``namespace_of(declarer, module_owner)``. A field with a name that does not
    resolve there is left out.

    Raises:
        IncorrectUsageError: A plain mixin, or a Pydantic model outside Protean,
            annotates a field of ``cls`` with a ``type`` statement declared after it.
    """
    _check_late_mixin_fields(cls, namespace_of)
    _check_late_outside_fields(cls, namespace_of)
    found: dict[str, Any] = {}
    for name in cls.model_fields:
        if not _waits_for_init(cls, name):
            continue
        declarer = _late_declarer(cls, name)
        raw, _, owner = _late_declarations(declarer)[name]
        annotation = _resolve_strings(
            raw, _NamespaceReader(namespace_of(declarer, owner))
        )
        if _holds_type_statement(annotation):
            found[name] = annotation
    return found


def _check_late_mixin_fields(
    cls: type, namespace_of: Callable[[type, type], Mapping[str, Any]]
) -> None:
    """Run the legal-type check on each plain mixin annotation that holds a late ``type`` statement."""
    for held in cls.__mro__:
        for mixin, name in vars(held).get(_LATE_MIXIN_FIELDS, ()):
            reader = _NamespaceReader(namespace_of(mixin, mixin))
            annotation = reader.evaluate(inspect.get_annotations(mixin)[name])
            annotation = _resolve_nested(annotation, reader)
            if _holds_type_statement(annotation):
                _check_each_annotation(held, mixin, {name: annotation}, reader, {})


def _check_late_outside_fields(
    cls: type[BaseModel], namespace_of: Callable[[type, type], Mapping[str, Any]]
) -> None:
    """Run the legal-type check on each field that a Pydantic model outside Protean declares above its ``type`` statement."""
    for name, info in cls.model_fields.items():
        if not (
            _holds_string(info.annotation) or _holds_type_statement(info.annotation)
        ):
            continue
        source = next(
            (held for held in cls.__mro__ if name in inspect.get_annotations(held)), cls
        )
        if issubclass(source, Element) or not issubclass(source, BaseModel):
            continue
        annotation = source.model_fields[name].annotation
        if _holds_string(annotation):
            annotation = _resolve_strings(
                inspect.get_annotations(source)[name],
                _NamespaceReader(namespace_of(source, source)),
            )
        # A field declared below its ``type`` statement keeps the type that Pydantic
        # resolved. A rebuild or a first instance resolves a late one the same way.
        elif _resolved_at_creation(source, name):
            continue
        if _holds_type_statement(annotation):
            check_annotation(source.__name__, name, annotation)


def _resolved_at_creation(source: type[BaseModel], name: str) -> bool:
    """Return whether the annotation of the field ``name`` in the body of ``source`` evaluates with the names bound before ``source``."""
    if sys.version_info >= (3, 14) and source.__annotate__:
        # Python evaluates the annotations on access, so only their text shows
        # the names they use.
        raw = annotationlib.get_annotations(source, format=annotationlib.Format.STRING)[
            name
        ]
    else:
        raw = inspect.get_annotations(source)[name]
    resolved = _resolve_strings(raw, _NamespaceReader(_names_bound_before(source)))
    return resolved is not _UNRESOLVED


def _names_bound_before(source: type[BaseModel]) -> dict[str, Any]:
    """Return the names that Pydantic had for the annotations of ``source`` when Python created it."""
    module = sys.modules.get(source.__module__)
    names = dict(vars(module)) if module else {}
    # A module's namespace keeps the order in which its names were first bound. The
    # outermost class is bound after its body runs. A class in a function is not
    # bound in the module, so the order says nothing about it.
    outermost = source.__qualname__.partition(".")[0]
    if "<locals>" not in source.__qualname__ and outermost in names:
        names = dict(
            itertools.takewhile(lambda item: item[0] != outermost, names.items())
        )
    # Pydantic stores the names of the enclosing function when it creates the class.
    enclosing = unpack_lenient_weakvaluedict(source.__pydantic_parent_namespace__)
    own_annots = inspect.get_annotations(source)
    return {
        **names,
        **(enclosing or {}),
        source.__name__: source,
        **{param.__name__: param for param in source.__type_params__},
        **{key: held for key, held in vars(source).items() if key not in own_annots},
    }


def expand_late_shared_type(
    cls: type, name: str, annotation: Any, registered: Mapping[str, type]
) -> tuple[Any, _SharedUse]:
    """Return the annotation of field ``name`` with its shared type expanded, and the shared types it uses.

    ``annotation`` comes from ``late_shared_annotations``. ``registered`` holds the
    registered elements by name.

    Raises:
        IncorrectUsageError: The shared type holds a ``field()``. Or a name quoted
            in the shared type means two classes, as ``settle_shared_names``
            raises. Or class creation refuses the declaration when the shared
            type comes first.
    """
    declarer = _late_declarer(cls, name)
    owner, value = declarer.__name__, _late_declarations(declarer)[name].value
    expanded, use = _expand_field_type(owner, name, annotation)
    if use is not None:
        quoted = _names_quoted_in(use)
        held = vars(declarer).get(_QUOTED_NAMES, {})
        setattr(declarer, _QUOTED_NAMES, {**held, name: quoted})
        _settle_declared_names(cls, name, declarer, quoted, registered, expanded)
        _refuse_late_options(use)
    check_element_reference(
        owner, getattr(declarer, "element_type", None), name, expanded
    )
    check_annotation(owner, name, expanded, _option_names(value, use)[0])
    if isinstance(value, FieldInfo):
        refuse_pydantic_default(owner, name, expanded)
    # The check refuses a ``type`` statement in every position that does not expand.
    assert use is not None, f"`{owner}.{name}` keeps a shared type unexpanded"
    return expanded, use


def _refuse_late_options(use: _SharedUse) -> None:
    # Pydantic reads the outermost ``field()`` first.
    for level in reversed((*use.item_levels, *use.levels)):
        if level.declaration is not None:
            source = get_args(level.alias.__value__)[0]
            raise _late_options_error(source, level.declaration)


def late_shared_field(
    cls: type, name: str, annotation: Any, use: _SharedUse
) -> tuple[FieldSpec, Any]:
    """Return the spec of a field whose shared type is declared after its class, and its Pydantic annotation.

    ``annotation`` and ``use`` come from ``expand_late_shared_type``. The spec
    equals the one the field gets when the shared type is declared first.
    ``install_late_shared_field`` puts both on ``cls``.

    Raises:
        IncorrectUsageError: The declaration or a default fails a check that
            ``resolve_fieldspecs`` runs.
    """
    if name in _late_declarations(cls):
        value = _late_declarations(cls)[name].value
        spec = _spec_from_shared_use(cls.__name__, name, use, value, annotation)
        _name_shared_type(spec, use, value)
        _check_resolved_spec(cls, name, spec, annotation, allow_mutable=False)
        return spec, spec.resolve_annotated()
    base = _base_of_field(cls, name)
    assert base is not None, f"no base of `{cls.__name__}` has the field `{name}`"
    if _waits_for_init(base, name):
        spec, resolved = late_shared_field(base, name, annotation, use)
        info = FieldInfo.from_annotation(resolved)
    else:
        spec = getattr(base, "__protean_field_meta__")[name]
        info = getattr(base, "__pydantic_fields__")[name]
    if replaces_only_default(cls, name):
        spec = _late_replaced_default(cls, name, base, spec, info)
    else:
        info = _with_late_mixin_floors(cls, name, base, info)
    # The spec holds the default, so the value given here is never read.
    field_info = _info_with_default(info, spec, None)
    return spec, Annotated[info.annotation, field_info, *info.metadata]


def _late_replaced_default(
    cls: type, name: str, base: type, spec: FieldSpec, info: FieldInfo
) -> FieldSpec:
    """Return the ``spec`` of ``base`` with the plain value that ``cls`` gives the field as its default.

    Raises:
        IncorrectUsageError: The value breaks a rule of the field.
    """
    default = getattr(cls, "__pydantic_fields__")[name].default
    value = Ellipsis if default is PydanticUndefined else default
    holder = vars(cls)[_REPLACED_DEFAULTS][name]
    inherited = _InheritedValue(name, value, base, holder)
    _check_inherited_value(
        cls, inherited, info, spec, _fields_with_input_validators(cls)
    )
    spec = _spec_with_default(spec, inherited, drop_shared=holder is cls)
    _check_frozen_init_false(cls.__name__, name, spec)
    _check_init_false(cls.__name__, name, spec)
    return spec


def _with_late_mixin_floors(
    cls: type, name: str, base: type, info: FieldInfo
) -> FieldInfo:
    """Return ``info`` with the floors of a plain mixin that annotates the field ``name`` before ``base`` does.

    Raises:
        IncorrectUsageError: The field's ``max_length`` or default breaks a floor.
    """
    own_annots = {k: v for k, v in inspect.get_annotations(cls).items() if k != name}
    for mixin, found, annotation, value in _mixin_fields(cls, own_annots):
        if found != name or value is not _UNSET or issubclass(base, mixin):
            continue
        floored = _floored_copy(annotation, info)
        if floored is not None:
            _check_floored_maximum(cls, mixin, name, floored)
            _check_floored_default(
                cls, name, annotation, floored, _fields_with_input_validators(cls)
            )
            return floored
    return info


def install_late_shared_field(
    cls: type, name: str, spec: FieldSpec, resolved: Any
) -> None:
    """Give the field ``name`` of ``cls`` the spec and annotation that ``late_shared_field`` returned.

    The caller rebuilds the model.
    """
    _install_spec(cls, name, spec, resolved)
    info = getattr(cls, "__pydantic_fields__")[name]
    if _holds_string(info.annotation):
        # The shared type holds a quoted type, such as ``list["Address"]``. Pydantic
        # evaluates only the fields with this mark when it rebuilds the model.
        info._complete = False
        info._original_annotation = resolved


class SharedTypeParts(NamedTuple):
    """What one ``type`` statement declares.

    ``spec`` holds the base type and the options of the statement's own
    ``field()``, and ``own_options`` holds those options alone. ``inner`` is the
    shared type the statement is built from. ``item`` is the shared type of each
    item, when the statement itself names the collection.
    """

    spec: FieldSpec
    own_options: dict[str, Any]
    inner: TypeAliasType | None
    item: TypeAliasType | None


def _shared_base(alias: TypeAliasType) -> tuple[Any, _SharedUse]:
    """Return the base type of a shared type a field uses, and the shared types it is built from."""
    # A shared type's name can start with an underscore, which a field name
    # cannot, so the spec's checks see a fixed field name.
    owner, name = alias.__name__, "value"
    base, use = _expand_field_type(owner, name, alias)
    assert use is not None, f"`{owner}` is not a shared type a field can use"
    return base, use


def holds_quoted_type(alias: TypeAliasType) -> bool:
    """Return whether the base type of a shared type a field uses holds a quoted type, such as ``list["Address"]``."""
    return _holds_string(_shared_base(alias)[0])


def read_shared_type(alias: TypeAliasType, resolved: Any = None) -> SharedTypeParts:
    """Return the base type, the options and the inner shared types of a ``type`` statement a field uses.

    ``resolved`` is the type the using field resolved for the statement. It
    replaces a base type that holds a quoted type.
    """
    base, use = _shared_base(alias)
    is_quoted = resolved is not None and _holds_string(base)
    if is_quoted:
        base = resolved
    options = use.levels[-1].own_options()
    # A shared type built from one with a converter needs that converter to
    # read its base type.
    conversion = {
        keyword: value
        for level in use.levels
        for keyword, value in level.own_options().items()
        if keyword in _CONVERSION_KEYWORDS
    }
    spec = _spec_from_declaration(
        alias.__name__,
        "value",
        _FieldDeclaration(_UNSET, None, {**conversion, **options}),
        base,
    )
    if not is_quoted:
        # A resolved type already holds the options of its item's shared type.
        spec._item_spec = _item_spec_from_shared_use(alias.__name__, "value", use)
    inner = use.levels[-2].alias if len(use.levels) > 1 else None
    item = use.item_levels[-1].alias if use.item_levels and inner is None else None
    return SharedTypeParts(spec, options, inner, item)


# ``TypeAdapter`` reads only a field's constraints. Given these model-field
# arguments, Pydantic warns that they do nothing.
_DEFAULT_SOURCES = ("default", "default_factory")
_DEFAULT_ARGUMENTS = (*_DEFAULT_SOURCES, "validate_default")

# Pydantic reads a string annotation that matches this as a class variable, even
# when the string does not evaluate.
_CLASS_VARIABLE_STRING = re.compile(r"((\w+\.)?Annotated\[)?(\w+\.)?ClassVar\[")


@dataclass(frozen=True)
class _DeclaredDefault:
    """A field's default, and the annotation that checks its value.

    ``annotation`` is ``_UNSET`` when Pydantic never validates the default, and
    ``_UNRESOLVED`` when the annotation does not evaluate.
    """

    name: str
    default: Any
    annotation: Any
    type_name: str


def _plain_default(value: Any, annotation: Any) -> tuple[Any, Any]:
    """Return the default a bare annotation declares and the annotation that checks it.

    Pydantic merges the class attribute with each ``Field(...)`` in the
    attribute or in ``Annotated[...]``. The default is ``_UNSET`` when the
    annotation declares no default. The annotation carries the merged
    constraints, and is ``_UNSET`` when the merge sets ``validate_default=False``.
    """
    if (
        value is Ellipsis
        or isinstance(value, _FieldDeclaration)
        or (not isinstance(value, FieldInfo) and _is_descriptor(value))
    ):
        return _UNSET, _UNSET
    if value is _UNSET:
        if get_origin(annotation) is not Annotated:
            return _UNSET, _UNSET
        info = FieldInfo.from_annotation(annotation)
    elif annotation is _UNRESOLVED:
        info = FieldInfo.from_annotated_attribute(Any, value)
    else:
        info = FieldInfo.from_annotated_attribute(annotation, value)
    default = info.default
    if default is PydanticUndefined or default is Ellipsis:
        return _UNSET, _UNSET
    if info.validate_default is False:
        return default, _UNSET
    if annotation is _UNRESOLVED:
        return default, _UNRESOLVED
    if info.metadata:
        return default, Annotated[info.annotation, *info.metadata]
    return default, info.annotation


def _waits_for_child(
    cls: type, annotation: Any, declaration: _FieldDeclaration
) -> bool:
    """Return whether a ``field()`` call on an aggregate or entity waits for ``Domain.init()``.

    A quoted name in the annotation can be a child entity, whose field
    ``Domain.init()`` builds with the call's options. A keyword checked
    against a quoted type alone, such as ``max_length`` on ``Optional["X"]``,
    raises at class creation as on any other element.
    """
    if not _holds_child_fields(cls) or not _holds_string(annotation):
        return False
    bare = _split_optional(annotation)[0]
    return not (
        isinstance(bare, ForwardRef) and any(map(_is_type_checked, declaration.options))
    )


def _holds_child_fields(cls: type) -> bool:
    return getattr(cls, "element_type", None) in _ASSOCIATED_ELEMENTS


def _holds_string(annotation: Any) -> bool:
    """Return whether the annotation holds a forward reference."""
    if isinstance(annotation, (str, ForwardRef)):
        return True
    if isinstance(annotation, list):
        # ``Callable[[A, B], C]`` keeps its parameter types in a list.
        return any(_holds_string(arg) for arg in annotation)
    origin = get_origin(annotation)
    if origin is Literal:
        return False
    args = get_args(annotation)
    if origin is Annotated:
        args = args[:1]
    return any(_holds_string(arg) for arg in args)


def _resolve_strings(
    annotation: Any, reader: _AnnotationReader, seen: frozenset[str] = frozenset()
) -> Any:
    """Return the annotation with each forward reference inside it evaluated.

    Return ``_UNRESOLVED`` when a reference does not evaluate, or when it sits
    in a form other than a union, ``Annotated[...]`` or a generic such as
    ``list[...]`` or ``typing.List[...]``, or when Python refuses the evaluated
    arguments, as for ``Optional["5"]``.
    """
    if not _holds_string(annotation):
        return annotation
    if isinstance(annotation, (str, ForwardRef)):
        text = annotation if isinstance(annotation, str) else annotation.__forward_arg__
        if text in seen:
            return _UNRESOLVED
        return _resolve_strings(reader.evaluate(text), reader, seen | {text})
    if get_origin(annotation) is Annotated:
        parts = get_args(annotation)[:1]
    else:
        parts = get_args(annotation)
    args = tuple(_resolve_strings(arg, reader, seen) for arg in parts)
    if any(arg is _UNRESOLVED for arg in args):
        return _UNRESOLVED
    try:
        return _with_arguments(annotation, args)
    except Exception:  # noqa: BLE001 - a string can evaluate to a value that is no type, and its ``__or__`` can raise any error
        return _UNRESOLVED


def _with_arguments(annotation: Any, args: tuple[Any, ...]) -> Any:
    """Return ``annotation`` with ``args`` as its type arguments, or ``_UNRESOLVED`` for a form that takes none."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return Annotated[args[0], *annotation.__metadata__]
    if origin is types.UnionType or origin is Union:
        return functools.reduce(operator.or_, args)
    # ``typing.List[...]`` and the other typing generics rebuild on their origin.
    if isinstance(annotation, types.GenericAlias) or isinstance(origin, type):
        return types.GenericAlias(origin, args)
    return _UNRESOLVED


def _resolve_nested(annotation: Any, reader: _AnnotationReader) -> Any:
    """Return the annotation with each reference inside it evaluated, such as ``list[str]`` for ``list["str"]``.

    An annotation with a reference that does not evaluate yet comes back as given.
    """
    if annotation is _UNRESOLVED:
        return annotation
    resolved = _resolve_strings(annotation, reader)
    return annotation if resolved is _UNRESOLVED else resolved


def _is_function_or_class(value: Any) -> bool:
    return inspect.isroutine(value) or isinstance(value, (type, functools.partial))


def _type_adapter(annotation: Any, config: ConfigDict) -> TypeAdapter[Any]:
    """Return an adapter for ``annotation`` that applies the element's model config."""
    # A model or dataclass carries its own config and refuses another.
    with contextlib.suppress(PydanticUserError):
        return TypeAdapter(annotation, config=config)
    return TypeAdapter(annotation)


def _check_default(
    declared: _DeclaredDefault, config: ConfigDict, *, allow_mutable: bool = False
) -> None:
    """Raise when a field's default is mutable, callable, or fails the field's validation.

    With ``allow_mutable``, a ``list``, ``dict`` or ``set`` is only validated.

    Raises:
        IncorrectUsageError: The default is a ``list``, ``dict`` or ``set``, a
            function or class, or a value that the field rejects.
    """
    name, default = declared.name, declared.default
    if isinstance(default, (list, dict, set)) and not allow_mutable:
        kind = type(default).__name__
        raise IncorrectUsageError(
            f"Field `{name}` has the mutable default `{reprlib.repr(default)}`. "
            f"Declare a function that builds a new {kind} for each instance, as "
            f"in `{name}: {declared.type_name} = field(default_factory={kind})`."
        )
    if _is_function_or_class(default):
        default_name = _callable_name(default)
        raise IncorrectUsageError(
            f"Field `{name}` has the default `{default_name}`, a function or "
            f"class. A default is a value and is never called. To call it for "
            f"each instance, pass `field(default_factory={default_name})`. To "
            f"hold it as the value, pass "
            f"`field(default_factory=lambda: {default_name})`."
        )
    if declared.annotation is _UNSET or declared.annotation is _UNRESOLVED:
        return
    try:
        # Validation can consume the default, such as an iterator. Pydantic
        # deep-copies the default for each instance, so the check validates a
        # copy. A default that does not copy fails there, at instance build.
        checked = copy.deepcopy(default)
    except (TypeError, copy.Error):
        return
    try:
        adapter = _type_adapter(declared.annotation, config)
        adapter.validate_python(checked)
    except (PydanticUserError, PydanticUndefinedAnnotation):
        # Pydantic cannot build a validator for the annotation yet, for example
        # when it names a class that is not fully defined. ``validate_default``
        # checks the default when an instance is built.
        return
    except (PydanticValidationError, ProteanValidationError) as exc:
        reason = (
            exc.errors()[0]["msg"]
            if isinstance(exc, PydanticValidationError)
            else str(exc)
        )
        raise IncorrectUsageError(
            f"Field `{name}` has the default `{reprlib.repr(default)}`, which the "
            f"field rejects: {reason}. Pass a value the field accepts."
        ) from exc


def _is_class_variable(annotation: Any, raw: Any) -> bool:
    if annotation is _UNRESOLVED:
        return isinstance(raw, str) and bool(_CLASS_VARIABLE_STRING.match(raw))
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return annotation is ClassVar or get_origin(annotation) is ClassVar


def _base_type_name(annotation: Any, raw: Any) -> str:
    if annotation is _UNRESOLVED:
        return str(raw)
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return _type_name(annotation)


def _own_defaults(
    cls: type,
    own_annots: Mapping[str, Any],
    evaluated: Mapping[str, Any],
    field_meta: Mapping[str, FieldSpec],
) -> Iterator[_DeclaredDefault]:
    """Yield the default of each field the class's own annotations declare."""
    namespace = vars(cls)
    for name, annotation in evaluated.items():
        raw = own_annots[name]
        if name.startswith("_") or _is_class_variable(annotation, raw):
            continue
        spec = field_meta.get(name)
        if spec is None:
            default, validated = _plain_default(namespace.get(name, _UNSET), annotation)
        elif spec._default_is_value:
            default, validated = _spec_default(spec)
        else:
            continue
        if default is not _UNSET:
            yield _DeclaredDefault(
                name, default, validated, _base_type_name(annotation, raw)
            )


def _spec_default(spec: FieldSpec) -> tuple[Any, Any]:
    """Return the default of ``spec``, and the annotation that validates it."""
    kwargs = spec.resolve_field_kwargs()
    for argument in _DEFAULT_ARGUMENTS:
        kwargs.pop(argument, None)
    return spec.default, _annotated(spec, kwargs)


def _check_spec_default(
    cls: type, name: str, spec: FieldSpec, annotation: Any, *, allow_mutable: bool
) -> None:
    """Run the checks ``_check_defaults`` runs on the default of one ``field()`` spec.

    Raises:
        IncorrectUsageError: The default is callable, an empty ``str`` the field
            refuses, or a value the field rejects. It is mutable, and
            ``allow_mutable`` is ``False``.
    """
    default, validated = _spec_default(spec)
    if default is _UNSET:
        return
    declared = _skip_type_check(
        _DeclaredDefault(name, default, validated, _type_name(annotation)),
        _fields_with_input_validators(cls),
    )
    _check_empty_default(declared, spec)
    _check_default(
        declared,
        getattr(cls, "model_config", ConfigDict()),
        allow_mutable=allow_mutable,
    )


def _defaults_from_bases(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[_DeclaredDefault]:
    """Yield the defaults of fields that ``cls`` takes from its bases unchecked.

    These are an inherited field that the class body assigns a plain value with
    no annotation, and each annotated field of a base that is not a Pydantic
    model. Pydantic folds both into the class's fields. A base that a Pydantic
    base already holds was checked with that base. ``own_annots`` holds the
    names that ``_replace_inherited_defaults`` checked, so they are left out.
    """
    yield from _body_defaults(cls, own_annots)
    for mixin, mixin_annots in _mixin_annotations(cls, own_annots):
        yield from _mixin_defaults(cls, mixin, mixin_annots)


def _body_defaults(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[_DeclaredDefault]:
    """Yield each inherited field that the class body assigns a plain value with no annotation."""
    inherited: Mapping[str, FieldInfo] = getattr(cls, "model_fields", {})
    for name, info in inherited.items():
        value = vars(cls).get(name, _UNSET)
        if name in own_annots or value is _UNSET:
            continue
        if isinstance(value, _NoClassValue) or not is_plain_value(value):
            continue
        annotation: Any = info.annotation
        if info.metadata:
            annotation = Annotated[annotation, *info.metadata]
        yield _DeclaredDefault(name, value, annotation, _type_name(info.annotation))


def _mixin_annotations(
    cls: type, own_annots: Mapping[str, Any], include_held: bool = False
) -> Iterator[tuple[type, dict[str, Any]]]:
    """Yield each base of ``cls`` that is not a Pydantic model, with its fields.

    The fields are the base's annotations that no earlier class in the MRO
    annotates. A base that a Pydantic base already holds is left out. With
    ``include_held``, a base that only domain elements hold is yielded too.
    """
    left_out: set[type] = set()
    for model in cls.__mro__[1:]:
        if issubclass(model, BaseModel) and not (
            include_held and issubclass(model, Element)
        ):
            left_out.update(model.__mro__)
    for base, fields in _plain_base_annotations(cls, own_annots):
        if base not in left_out:
            yield base, fields


def _plain_base_annotations(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[tuple[type, dict[str, Any]]]:
    """Yield each base of ``cls`` that is not a Pydantic model and adds annotations no earlier class in the MRO makes.

    Each base comes with those annotations.
    """
    # As in Pydantic, the first class in the MRO that annotates a name declares
    # the field, so a later annotation of that name is never a field.
    declared = set(own_annots)
    for base in cls.__mro__[1:]:
        base_annots = inspect.get_annotations(base)
        if not issubclass(base, BaseModel):
            fields = {k: v for k, v in base_annots.items() if k not in declared}
            if fields:
                yield base, fields
        declared.update(base_annots)


def _class_value(cls: type, name: str) -> Any:
    """Return the value the first class in the MRO holds for ``name``, or ``_UNSET``.

    A ``field()`` declaration counts as no value, as it does for Pydantic.
    """
    value = next(
        (vars(held)[name] for held in cls.__mro__ if name in vars(held)), _UNSET
    )
    return _UNSET if isinstance(value, _FieldDeclaration) else value


def _hide_mixin_values(
    cls: type, annotated: set[str], with_call_or_value: set[str]
) -> None:
    """Hide each value a plain mixin holds for a field that ``cls`` declares itself.

    ``annotated`` names the fields that ``cls`` annotates, and
    ``with_call_or_value`` those it gives a field call, a ``FieldSpec`` or a plain
    default. A bare annotation hides the value only when a plain mixin declares the field with
    ``field()``.
    """
    mixins = [base for base in cls.__mro__[1:] if not issubclass(base, BaseModel)]
    for name in annotated | with_call_or_value:
        if name.startswith("_") or name in vars(cls):
            continue
        holder = next((base for base in cls.__mro__ if name in vars(base)), None)
        if holder not in mixins:
            continue
        if name in with_call_or_value or any(
            isinstance(vars(mixin).get(name), _FieldDeclaration) for mixin in mixins
        ):
            # Pydantic reads a default with ``getattr``, for ``cls`` and for
            # each subclass, so the mixin's value would replace the field's own.
            setattr(cls, name, _NoClassValue())


def refuse_reserved_field_name(cls: type) -> None:
    """Refuse a field named ``element_type`` that ``cls`` or a class in its MRO declares.

    ``cls.element_type`` holds the element's kind. A value that is not a field
    passes when the name has a ``ClassVar`` annotation or none. A string annotation
    that does not evaluate passes only when it starts with ``ClassVar[`` or
    ``Annotated[ClassVar[``, with or without a module prefix. A quoted ``ClassVar``
    inside an unquoted ``Annotated`` counts as a field. The link that a
    ``_Reference`` stores under the name passes.

    Raises:
        IncorrectUsageError: ``cls`` or a base declares the field.
    """
    # Pydantic resolves an inherited annotation against the function that declares
    # ``cls`` too.
    enclosing = unpack_lenient_weakvaluedict(
        getattr(cls, "__pydantic_parent_namespace__", None)
    )
    for held in cls.__mro__:
        # The later mixin checks do not read ``enclosing``. They take a local
        # ``ClassVar`` alias on a plain mixin for a field and replace the kind.
        names = enclosing if issubclass(held, BaseModel) else None
        if not _declares_field(held, "element_type", names):
            continue
        source = "" if held is cls else f"has a base class `{held.__name__}` that "
        raise IncorrectUsageError(
            f"`{cls.__name__}` {source}declares a field named `element_type`. "
            f"Protean stores the element's kind, such as aggregate or event, in "
            f"the class attribute `element_type`. Rename the field."
        )


def _declares_field(cls: type, name: str, enclosing: Mapping[str, Any] | None) -> bool:
    """Return whether the body of ``cls`` declares ``name`` as a field.

    A string annotation can use the names in ``enclosing``.
    """
    value = vars(cls).get(name)
    # ``domain.init()`` sets the link of a ``_Reference`` with a string target on
    # the class, and a later subclass finds it there.
    if isinstance(value, (FieldSpec, _FieldBase, _FieldDeclaration)) and not isinstance(
        value, _ReferenceField
    ):
        return True
    annots = inspect.get_annotations(cls)
    if name not in annots:
        return False
    raw = annots[name]
    # Pydantic resolves an alias that the class body annotates, such as
    # ``Kind: ClassVar[Any] = ClassVar[int]``. The later mixin checks do not, and
    # would replace the kind.
    hidden = {name: raw} if issubclass(cls, BaseModel) else annots
    reader = _AnnotationReader(cls, hidden, enclosing)
    annotation = reader.evaluate(raw)
    if "__pydantic_fields__" in vars(cls):
        # On a finished element, a local alias sits quoted inside ``Annotated``.
        annotation = _resolve_nested(annotation, reader)
    return not _is_class_variable(annotation, raw)


def adopt_mixin_declarations(cls: type) -> None:
    """Move each ``field()`` that ``cls`` takes from a plain mixin onto ``cls``, with its annotation.

    ``cls`` then declares the field itself. The mixin stays unchanged. A mixin
    that a Pydantic base of ``cls`` already holds is left out. An annotation
    resolves in the mixin's module, and one that does not resolve moves as
    written.

    A plain value for the name on ``cls``, or on a class before the mixin in the
    MRO, replaces the declaration's default. A ``FieldSpec`` or a descriptor
    there keeps the declaration off ``cls``.

    Raises:
        IncorrectUsageError: ``cls``, or a class before the mixin in the MRO,
            gives the name a ``field()`` and no annotation, or gives a
            ``timestamp()`` field a plain value.
    """
    own_annots = inspect.get_annotations(cls)
    adopted: dict[str, Any] = {}
    adopted_from: dict[str, type] = {}
    mixins: dict[str, type] = {}
    # Pydantic orders the fields from the last class in the MRO to the first.
    for mixin, fields in reversed(list(_mixin_annotations(cls, own_annots))):
        reader = _AnnotationReader(mixin, inspect.get_annotations(mixin))
        for name, raw in fields.items():
            declaration = _mixin_declaration(cls, mixin, name)
            if declaration is None:
                continue
            annotation = _resolve_nested(reader.evaluate(raw), reader)
            adopted[name] = raw if annotation is _UNRESOLVED else annotation
            if annotation is _UNRESOLVED or _holds_string(annotation):
                adopted_from[name] = mixin
            mixins[name] = mixin
            setattr(cls, name, declaration)
    if adopted_from:
        setattr(cls, _ADOPTED_FROM, adopted_from)
    if adopted:
        setattr(cls, _DECLARING_MIXINS, mixins)
        cls.__annotations__ = {**adopted, **own_annots}


def _mixin_declaration(cls: type, mixin: type, name: str) -> _FieldDeclaration | None:
    """Return the ``field()`` that ``cls`` takes for ``name``, which ``mixin`` annotates, or ``None``."""
    before_mixin = cls.__mro__[: cls.__mro__.index(mixin)]
    # A field can share its name with a method of ``BaseModel``, such as ``schema``.
    override = next(
        (
            vars(held)[name]
            for held in before_mixin
            if held is not BaseModel and name in vars(held)
        ),
        _UNSET,
    )
    if isinstance(override, _FieldDeclaration):
        raise _unannotated_declaration_error(name, override)
    declaration = vars(mixin).get(name)
    if not isinstance(declaration, _FieldDeclaration):
        return None
    if override is _UNSET:
        return declaration
    if isinstance(override, (FieldSpec, _FieldBase)) or _is_descriptor(override):
        return None
    if "time_role" in declaration.options:
        raise _time_role_default_error(cls, name, override, mixin)
    return declaration.with_default(override)


def _time_role_default_error(
    cls: type, name: str, value: Any, declarer: type
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Field `{name}` of `{cls.__name__}` gets the plain value "
        f"`{value!r}`, and `{declarer.__name__}` declares it with "
        f"`timestamp()`. Protean fills the field from the domain clock, so it "
        f"takes no default. Remove the value, or annotate `{name}` on "
        f"`{cls.__name__}` to declare another field."
    )


class _InheritedValue(NamedTuple):
    """A plain value that reaches a field ``cls`` inherits.

    ``base`` is the direct base whose field ``cls`` takes, and ``holder`` the
    class whose body holds the value.
    """

    name: str
    value: Any
    base: type
    holder: type


@dataclass
class _ReplacedDefaults:
    """The inherited fields that take another default on an element class.

    ``holders`` maps every field to the class whose body holds the value.
    ``annotations`` holds the annotation of a field with its rules and new default,
    and leaves out a field that stays a class attribute for Pydantic. ``specs`` holds
    the spec of each field that has one. ``deferred`` holds each ``field()`` that waits
    for ``Domain.init()``. ``unresolved`` names the fields in ``annotations`` whose
    annotation did not resolve when the class that declares them was created.
    """

    annotations: dict[str, Any] = dataclass_field(default_factory=dict)
    specs: dict[str, FieldSpec] = dataclass_field(default_factory=dict)
    deferred: dict[str, _FieldDeclaration] = dataclass_field(default_factory=dict)
    unresolved: set[str] = dataclass_field(default_factory=set)
    holders: dict[str, type] = dataclass_field(default_factory=dict)


def _replace_inherited_defaults(
    cls: type, own_annots: Mapping[str, Any]
) -> _ReplacedDefaults:
    """Give each field that ``cls`` inherits the plain value that reaches it as its default.

    The value leaves ``cls``. A field whose annotation holds a name that does not
    resolve yet, or a value object class named by a string, stays a class attribute
    for Pydantic, a ``FieldInfo`` with the rules of the base's field. A value that
    a base passed over or already took as its default is hidden on ``cls``.

    Raises:
        IncorrectUsageError: A value breaks a rule of its field, or replaces the
            value of a ``timestamp()`` field. The class body holds a ``list``,
            ``dict`` or ``set``. A mixin holds a Pydantic ``Field(...)``. A value
            other than ``...`` replaces the value of a ``field(identifier=True)`` or
            ``auto(identifier=True)``. A value reaches a field that the base holds
            as a descriptor, such as ``_HasMany()``.
    """
    replaced = _ReplacedDefaults()
    if _is_framework_class(cls):
        values = []
    else:
        _refuse_values_over_descriptors(cls, own_annots)
        values = list(_inherited_values(cls, own_annots))
    _hide_other_values(cls, own_annots, {inherited.name for inherited in values})
    pre_validated = _fields_with_input_validators(cls) if values else set()
    for inherited in values:
        _replace_inherited_default(cls, inherited, pre_validated, replaced)
    return replaced


def _replace_inherited_default(
    cls: type,
    inherited: _InheritedValue,
    pre_validated: set[str],
    replaced: _ReplacedDefaults,
) -> None:
    """Check one plain value, take it off ``cls`` and add its field to ``replaced``."""
    name, base = inherited.name, inherited.base
    info: FieldInfo = getattr(base, "model_fields")[name]
    spec = getattr(base, "__protean_field_meta__", {}).get(name)
    declaration = deferred_fields(base).get(name)
    _refuse_value_without_default(cls, inherited, spec, declaration)
    inherited = _with_status_value(inherited, spec)
    _check_inherited_value(cls, inherited, info, spec, pre_validated)
    if name in vars(cls):
        delattr(cls, name)
    if spec is not None:
        spec = _spec_with_default(spec, inherited, drop_shared=inherited.holder is cls)
        _check_frozen_init_false(cls.__name__, name, spec)
        _check_init_false(cls.__name__, name, spec)
        replaced.specs[name] = spec
    if declaration is not None:
        replaced.deferred[name] = _declaration_with_default(declaration, inherited)
    replaced.holders[name] = inherited.holder
    field_info = _info_with_default(info, spec, inherited.value)
    metadata = _metadata_with_default(info, inherited.value)
    if _holds_string(info.annotation):
        # ``Domain.init()`` resolves the name in the base's annotation, and
        # reads the options from the class attribute.
        field_info.metadata = metadata
        setattr(cls, name, field_info)
        return
    # Pydantic would read the default from a base's value.
    _hide_base_value(cls, name, include_annotated=True)
    replaced.annotations[name] = Annotated[info.annotation, field_info, *metadata]
    if _is_unresolved_field(base, name):
        replaced.unresolved.add(name)


def _metadata_with_default(info: FieldInfo, value: Any) -> list[Any]:
    """Return the metadata of ``info``, with ``value`` as the default that a ``_LateValueCheck`` in it checks."""
    late_check = _LateValueCheck(_UNSET if value is Ellipsis else value)
    return [
        late_check if isinstance(item, _LateValueCheck) else item
        for item in info.metadata
    ]


def _with_status_value(
    inherited: _InheritedValue, spec: FieldSpec | None
) -> _InheritedValue:
    """Return ``inherited`` with an Enum member over a field of kind ``status`` as the member's value."""
    is_status = spec is not None and spec.field_kind == "status"
    if is_status and isinstance(inherited.value, Enum):
        return inherited._replace(value=inherited.value.value)
    return inherited


def _inherited_values(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[_InheritedValue]:
    """Yield each plain value over a field that ``cls`` inherits and does not annotate."""
    for name, base in inherited_field_bases(cls.__bases__).items():
        if name in own_annots or not takes_plain_default(cls.__mro__[1:], base, name):
            continue
        holder = _plain_value_holder(cls, name, base)
        if holder is not None:
            yield _InheritedValue(name, vars(holder)[name], base, holder)


def replaces_only_default(cls: type, name: str) -> bool:
    """Return whether ``cls`` gives the inherited field ``name`` a default and declares no type for it."""
    return name in vars(cls).get(_REPLACED_DEFAULTS, ())


def inherited_descriptors(bases: Iterable[type]) -> dict[str, type]:
    """Return the first class in ``bases`` that has each descriptor field, by field name.

    These are the fields that an entity keeps as a class attribute, such as
    ``_Reference()``, ``_HasOne()`` and ``_HasMany()``.
    """
    found: dict[str, type] = {}
    for base in bases:
        attributes: dict[str, Any] = {}
        for held in base.__mro__ if issubclass(base, Element) else ():
            attributes = {**vars(held), **attributes}
        for name, value in attributes.items():
            # The field that stores a reference's identifier has no declaration.
            if isinstance(value, _FieldBase) and not isinstance(value, _ReferenceField):
                found.setdefault(name, base)
    return found


def _refuse_values_over_descriptors(cls: type, own_annots: Mapping[str, Any]) -> None:
    """Raise for a plain value over an inherited descriptor field, which takes no default.

    Raises:
        IncorrectUsageError: The class body or another base holds the value.
    """
    for name, base in inherited_descriptors(cls.__bases__).items():
        others = [held for held in cls.__mro__[1:] if not issubclass(base, held)]
        if name in own_annots or any(_annotates_field(held, name) for held in others):
            continue
        holder = _plain_value_holder(cls, name, base)
        if holder is None:
            continue
        descriptor = inspect.getattr_static(base, name)
        kind = descriptor.noun or f"`{type(descriptor).__name__}` field"
        raise IncorrectUsageError(
            f"Field `{name}` of `{cls.__name__}` gets the plain value "
            f"`{reprlib.repr(vars(holder)[name])}` from `{holder.__name__}`, and "
            f"`{base.__name__}` has it as a {kind}, which takes no default. "
            f"Remove the value or rename it."
        )


def inherited_field_bases(bases: Iterable[type]) -> dict[str, type]:
    """Return the first class in ``bases`` that has each field, by field name.

    Pydantic copies an inherited field from that class.
    """
    found: dict[str, type] = {}
    for base in bases:
        for name in getattr(base, "__pydantic_fields__", {}):
            found.setdefault(name, base)
    return found


def takes_plain_default(mro: Iterable[type], base: type, name: str) -> bool:
    """Return whether a plain value over the field ``name`` of ``base`` replaces only its default.

    ``mro`` holds the classes after the subclass in its MRO. The answer is
    ``False`` for a field that a Pydantic model outside Protean declares, for one
    that a plain mixin of the subclass annotates before ``base`` does, and for one
    that no class in ``mro`` annotates.
    """
    nearest = next(
        (held for held in mro if name in inspect.get_annotations(held)), None
    )
    if nearest is None or not (
        issubclass(nearest, BaseModel) or issubclass(base, nearest)
    ):
        return False
    for held in base.__mro__:
        if issubclass(held, Element) and name in inspect.get_annotations(held):
            return True
        if name in getattr(held, "__pydantic_fields__", {}) and not issubclass(
            held, Element
        ):
            return False
    return True


def _plain_value_holder(cls: type, name: str, base: type) -> type | None:
    """Return the class whose body gives the field ``name`` that ``cls`` takes from ``base`` a plain value, or ``None``.

    The search passes over a class that ``base`` holds, because ``base`` resolved its
    own default. It also passes over a class whose value another base replaced. Of the
    other classes with a value, only the first in the MRO counts. The result is
    ``None`` when that class is a base that annotates the name, when it is a Pydantic
    model outside Protean, or when its value is not a plain value.

    Raises:
        IncorrectUsageError: The value is a Pydantic ``Field(...)`` on a base.
    """
    holder = next(
        (
            held
            for held in cls.__mro__
            if name in vars(held)
            and not isinstance(vars(held)[name], _NoClassValue)
            and not issubclass(base, held)
            and not _is_replaced(cls, held, name)
        ),
        None,
    )
    if holder is None:
        return None
    if holder is not cls:
        outside = issubclass(holder, BaseModel) and not issubclass(holder, Element)
        if outside or _annotates_field(holder, name):
            return None
        if isinstance(vars(holder)[name], FieldInfo):
            refuse_pydantic_default(cls.__name__, name, None)
    return holder if is_plain_value(vars(holder)[name]) else None


def _annotates_field(cls: type, name: str) -> bool:
    """Return whether the body of ``cls`` annotates ``name``, and not as a ``ClassVar``."""
    annots = inspect.get_annotations(cls)
    if name not in annots:
        return False
    raw = annots[name]
    return not _is_class_variable(_UNRESOLVED if isinstance(raw, str) else raw, raw)


def _is_replaced(cls: type, holder: type, name: str) -> bool:
    """Return whether a base of ``cls`` that inherits from ``holder`` gives the field ``name`` another value or declaration."""
    for held in cls.__mro__[1 : cls.__mro__.index(holder)]:
        if not issubclass(held, holder):
            continue
        holders: Mapping[str, type] = vars(held).get(_REPLACED_DEFAULTS, {})
        if name in holders or name in inspect.get_annotations(held):
            return holders.get(name) is not holder
    return False


def is_plain_value(value: Any) -> bool:
    """Return whether a class attribute is a value, and declares no field or computed attribute."""
    if isinstance(value, (FieldSpec, _FieldBase, _FieldDeclaration)):
        return False
    if _is_descriptor(value):
        return False
    return _is_function_or_class(value) or not hasattr(type(value), "__get__")


def _hide_other_values(
    cls: type, own_annots: Mapping[str, Any], replaced: set[str]
) -> None:
    """Hide a base's plain value for each field outside ``replaced`` that ``takes_plain_default`` accepts.

    Pydantic then copies the base's field. ``_hide_base_value`` states which
    values stay visible. A mixin that annotates the name is left to
    ``_apply_mixin_floors``.
    """
    for name, base in inherited_field_bases(cls.__bases__).items():
        if name in own_annots or name in replaced:
            continue
        if takes_plain_default(cls.__mro__[1:], base, name):
            _hide_base_value(cls, name)


def _hide_base_value(cls: type, name: str, *, include_annotated: bool = False) -> None:
    """Hide the plain value that Pydantic would read from a base for the field ``name`` of ``cls``.

    These values stay visible: a function or a class on an element class, any value
    on a Pydantic model outside Protean, and a value on a class that annotates the
    name, unless ``include_annotated`` is ``True``.
    """
    holder = next((held for held in cls.__mro__ if name in vars(held)), None)
    if holder in (None, cls):
        return
    if _annotates_field(holder, name) and not include_annotated:
        return
    value = vars(holder)[name]
    if isinstance(value, _NoClassValue) or not is_plain_value(value):
        return
    if issubclass(holder, BaseModel) and (
        not issubclass(holder, Element) or _is_function_or_class(value)
    ):
        return
    setattr(cls, name, _PassedOverValue(cls, name))


def _refuse_value_without_default(
    cls: type,
    inherited: _InheritedValue,
    spec: FieldSpec | None,
    declaration: _FieldDeclaration | None,
) -> None:
    """Raise when the inherited field refuses the plain value as a default.

    Raises:
        IncorrectUsageError: The base declares the field with ``timestamp()``. Or
            the base declares it with ``identifier=True`` in ``field()`` or
            ``auto()``, and the value is not ``...``.
    """
    name, value, base, _ = inherited
    options = declaration.options if declaration is not None else {}
    if options.get("time_role") or (spec is not None and spec.time_role is not None):
        declarer = next(
            held for held in base.__mro__ if name in inspect.get_annotations(held)
        )
        raise _time_role_default_error(cls, name, value, declarer)
    identifies = options.get("identifier") or (
        spec is not None and spec.identifier and spec._from_annotation
    )
    if identifies and value is not Ellipsis:
        raise _identifier_default_error(cls.__name__, name)


def _check_inherited_value(
    cls: type,
    inherited: _InheritedValue,
    info: FieldInfo,
    spec: FieldSpec | None,
    pre_validated: set[str],
) -> None:
    """Check a plain value against the rules of the field it reaches.

    Raises:
        IncorrectUsageError: The field rejects the value, the value is a function
            or class, or the body of ``cls`` holds a mutable value.
    """
    if inherited.value is Ellipsis:
        return
    annotation: Any = info.annotation
    if _holds_string(annotation):
        annotation = _UNRESOLVED
    elif info.metadata:
        annotation = Annotated[annotation, *info.metadata]
    declared = _skip_type_check(
        _DeclaredDefault(
            inherited.name, inherited.value, annotation, _type_name(info.annotation)
        ),
        pre_validated,
    )
    if spec is None and any(isinstance(item, MinLen) for item in info.metadata):
        # The bare annotation of a plain mixin builds no spec and has the floor.
        floored = _spec_from_annotation(info.annotation, _UNSET, None)
        _check_empty_default(declared, floored, mixin_user=cls.__name__)
    _check_empty_default(declared, spec)
    # Each instance gets its own copy of a mixin's mutable value.
    _check_default(
        declared,
        getattr(cls, "model_config", ConfigDict()),
        allow_mutable=inherited.holder is not cls,
    )


def _spec_with_default(
    spec: FieldSpec, inherited: _InheritedValue, *, drop_shared: bool
) -> FieldSpec:
    """Return a copy of ``spec`` with the plain value as its default.

    ``...`` clears the default of the copy and sets ``required``. With
    ``drop_shared``, the copy names no shared type, and the IR lists the options
    on the field.
    """
    value = inherited.value
    copied = copy.copy(spec)
    copied.default_factory = None
    copied._none_default = False
    copied._default_is_value = True
    if value is Ellipsis:
        copied.default = _UNSET
        copied.required = True
    else:
        copied.default = value
    if drop_shared and spec._shared_alias is not None:
        copied.shared_type = copied._shared_alias = None
    return copied


def _declaration_with_default(
    declaration: _FieldDeclaration, inherited: _InheritedValue
) -> _FieldDeclaration:
    """Return a copy of ``declaration`` with the plain value as its default, which each instance copies."""
    copied = declaration.with_default(inherited.value)
    copied.copies_default = True
    return copied


def _info_with_default(
    info: FieldInfo, spec: FieldSpec | None, value: Any
) -> FieldInfo:
    """Return a Pydantic field with the attributes of ``info``, a new default and no constraints.

    With a ``spec``, the default comes from ``spec.resolve_field_kwargs()``, which
    can generate an identity. Without one, ``value`` is the default, and ``...``
    sets none.
    """
    attributes = {
        name: set_value
        for name, set_value in info._attributes_set.items()
        if name not in (*FieldInfo.metadata_lookup, "annotation", *_DEFAULT_SOURCES)
    }
    if spec is not None:
        kwargs = spec.resolve_field_kwargs()
        names = (*_DEFAULT_SOURCES, "validate_default", "json_schema_extra")
        for name in names:
            attributes.pop(name, None)
        attributes.update({name: kwargs[name] for name in names if name in kwargs})
    elif value is not Ellipsis:
        attributes["default"] = value
    field_info: FieldInfo = PydanticField(**attributes)
    return field_info


def _mixin_defaults(
    cls: type, mixin: type, mixin_annots: Mapping[str, Any]
) -> Iterator[_DeclaredDefault]:
    """Yield the plain default of each field that ``mixin`` annotates."""
    reader = _AnnotationReader(mixin, mixin_annots)
    for name, raw in mixin_annots.items():
        annotation = reader.evaluate(raw)
        # Pydantic reads the default from ``cls``, so a class earlier in the MRO
        # can replace the mixin's value.
        value = _class_value(cls, name)
        if (
            name.startswith("_")
            or _is_class_variable(annotation, raw)
            or isinstance(value, (FieldSpec, _FieldBase))
        ):
            continue
        default, validated = _plain_default(value, annotation)
        if default is not _UNSET:
            yield _DeclaredDefault(
                name,
                default,
                _resolve_strings(validated, reader),
                _base_type_name(annotation, raw),
            )


def _fields_with_input_validators(cls: type) -> set[str]:
    """Return the names of fields that a validator sees before type validation.

    These are the fields of a ``field_validator`` in ``before``, ``wrap`` or
    ``plain`` mode and of a ``validator`` with ``pre=True``, in the set Pydantic
    builds for ``cls``, where a validator overrides a base's of the same name.
    ``"*"`` stands for every field.
    """
    field_validators: dict[str, FieldValidatorDecoratorInfo] = {}
    validators: dict[str, ValidatorDecoratorInfo] = {}
    # ``DecoratorInfos.build`` would do this walk, but before Pydantic 2.13 it
    # replaces the validator descriptors on the class, and the metaclass then
    # finds no validators to collect.
    for klass in reversed(cls.__mro__):
        built: DecoratorInfos | None = klass.__dict__.get("__pydantic_decorators__")
        if built is not None:
            field_validators.update(
                (name, decorator.info)
                for name, decorator in built.field_validators.items()
            )
            validators.update(
                (name, decorator.info) for name, decorator in built.validators.items()
            )
            continue
        for name, value in vars(klass).items():
            if not isinstance(value, PydanticDescriptorProxy):
                continue
            info = value.decorator_info
            if isinstance(info, FieldValidatorDecoratorInfo):
                field_validators[name] = info
            elif isinstance(info, ValidatorDecoratorInfo):
                validators[name] = info
    infos: list[FieldValidatorDecoratorInfo | ValidatorDecoratorInfo] = [
        *field_validators.values(),
        *validators.values(),
    ]
    return {name for info in infos if info.mode != "after" for name in info.fields}


def _check_defaults(
    cls: type,
    own_annots: Mapping[str, Any],
    evaluated: Mapping[str, Any],
    field_meta: Mapping[str, FieldSpec],
    reader: _AnnotationReader,
) -> None:
    """Check the defaults that the class declares or takes unchecked from a base.

    The check covers the class's own annotations and the annotations of a base
    that is not a Pydantic model. It also covers a plain value with no annotation
    that the class body assigns to an inherited field, unless
    ``_replace_inherited_defaults`` checked that value. A ``ClassVar``, a name
    that starts with ``_`` and a field declared with a ``FieldSpec`` such as
    ``FieldSpec(str)`` keep their default unchecked. So does every field of a class the
    framework builds, whose defaults are copies of a source element's. A default
    whose annotation does not resolve gets no type check, and neither does the
    default of a field that a ``before``, ``wrap`` or ``plain`` validator
    receives.

    Raises:
        IncorrectUsageError: A default is mutable, callable, or fails the field's
            validation.
    """
    if vars(cls).get(FRAMEWORK_BUILT):
        return
    config: ConfigDict = getattr(cls, "model_config", ConfigDict())
    # A validator that runs before type validation can turn the default into a
    # value the type accepts, so ``validate_default`` checks it at instance build.
    pre_validated = _fields_with_input_validators(cls)
    for declared in _own_defaults(cls, own_annots, evaluated, field_meta):
        resolved = _resolve_strings(declared.annotation, reader)
        declared = _skip_type_check(
            replace(declared, annotation=resolved), pre_validated
        )
        _check_empty_default(declared, field_meta.get(declared.name))
        _check_default(declared, config)
    inherited_meta: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    for declared in _defaults_from_bases(cls, own_annots):
        declared = _skip_type_check(declared, pre_validated)
        _check_empty_default(declared, inherited_meta.get(declared.name))
        _check_default(declared, config)


def _check_empty_default(
    declared: _DeclaredDefault, spec: FieldSpec | None, mixin_user: str | None = None
) -> None:
    """Raise when a ``str`` with no ``| None`` and no ``min_length`` defaults to ``""``.

    ``mixin_user`` is the name of the element class when a plain mixin annotates
    the field.

    Raises:
        IncorrectUsageError: The default is ``""`` and the field's floor of 1
            character refuses it.
    """
    if (
        spec is None
        or declared.annotation is _UNSET
        or spec._accepts_none is not False
        or spec.min_length is not None
        or not _holds_text(spec)
        or not isinstance(declared.default, str)
        or declared.default != ""
    ):
        return
    name = declared.name
    remedy = (
        "add `min_length=0` to the field"
        if mixin_user is None
        else f"declare the field on `{mixin_user}` with `min_length=0`"
    )
    raise IncorrectUsageError(
        f'Field `{name}` has the default `""`, and a `str` with no `| None` '
        f'refuses `""`. To allow an empty value, {remedy}, as in '
        f'`{name}: str = field(default="", min_length=0)`.'
    )


def _skip_type_check(
    declared: _DeclaredDefault, pre_validated: set[str]
) -> _DeclaredDefault:
    if "*" in pre_validated or declared.name in pre_validated:
        return replace(declared, annotation=_UNSET)
    return declared


def _check_frozen_init_false(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when a frozen ``init=False`` field has no value to start with.

    An ``| None`` annotation alone does not count as a default here. An
    explicit ``default=None`` does, and so do a generated identity value and
    a time role, which the constructor fills.

    Raises:
        IncorrectUsageError: ``spec.frozen`` is ``True``, ``spec.init`` is
            ``False``, the field is not generated, has no time role, and has
            no default and no default factory.
    """
    if (
        spec.frozen
        and not spec.init
        and spec.field_kind != "auto"
        and spec.default is _UNSET
        and spec.default_factory is None
        and not spec._none_default
        and spec.time_role is None
    ):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` has `frozen=True`, `init=False` and "
            f"no default, so nothing can give it a value. Add a `default` or "
            f"a `default_factory`."
        )


def _check_init_false(owner: str, name: str, spec: FieldSpec) -> None:
    """Raise when an ``init=False`` field has no value to start with.

    An annotation-driven ``auto`` field needs no declared default because its
    factory generates the value.

    Raises:
        IncorrectUsageError: ``spec.init`` is ``False``, and the field has no
            default, no default factory and no ``| None``.
    """
    if (
        not spec.init
        and not spec._annotated_auto
        and spec.required
        and spec.default is _UNSET
        and spec.default_factory is None
    ):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` has `init=False` and no default, so "
            f"nothing can give it a value. Add a `default`, a `default_factory` "
            f"or `| None`."
        )


def _check_legal_annotations(
    cls: type,
    annotations: Mapping[str, Any],
    reader: _AnnotationReader,
    shared_uses: Mapping[str, _SharedUse],
) -> None:
    """Raise when an annotation the class takes as a type is not a legal field type.

    The check reads the class's own annotations and those of each base that is
    not a Pydantic model, since Pydantic folds both into the class's fields.
    ``shared_uses`` holds the shared types of the class's own annotations. The
    mixin annotations that do not resolve stay on ``cls`` for ``Domain.init()``.
    """
    if _is_framework_class(cls):
        return
    _check_each_annotation(cls, cls, annotations, reader, shared_uses)
    late: list[tuple[type, str]] = []
    for mixin, mixin_annots in _mixin_annotations(cls, annotations):
        if _is_framework_class(mixin):
            continue
        mixin_reader = _AnnotationReader(mixin, mixin_annots)
        evaluated = {
            name: mixin_reader.evaluate(raw) for name, raw in mixin_annots.items()
        }
        _check_each_annotation(cls, mixin, evaluated, mixin_reader, {})
        late.extend(
            (mixin, name)
            for name, annotation in evaluated.items()
            if annotation is _UNRESOLVED or _holds_string(annotation)
        )
    if late:
        setattr(cls, _LATE_MIXIN_FIELDS, late)


def _check_each_annotation(
    cls: type,
    owner: type,
    annotations: Mapping[str, Any],
    reader: _AnnotationReader,
    shared_uses: Mapping[str, _SharedUse],
) -> None:
    for name, annotation in annotations.items():
        # Pydantic reads the default from ``cls``, so a class earlier in the MRO
        # can replace the owner's value.
        default = next(
            (vars(held)[name] for held in cls.__mro__ if name in vars(held)), _UNSET
        )
        if _skips_legal_check(name, annotation, default):
            refuse_association_field(
                owner.__name__, getattr(cls, "element_type", None), name, annotation
            )
            # A ``Field(...)`` default on a field declaration annotation, such as
            # ``name: FieldSpec(str) = Field(alias="n")``, still reaches Pydantic.
            if isinstance(annotation, (FieldSpec, _FieldBase)) and isinstance(
                default, FieldInfo
            ):
                refuse_pydantic_default(owner.__name__, name, annotation)
            if _states_a_field_type(name, annotation, default):
                written = _as_written(annotation, shared_uses.get(name))
                _check_beside(cls, owner, name, written, reader)
            continue
        checked = _check_element_reference(cls, owner, name, annotation, reader)
        # Pydantic gives the owner's bare annotation none of the options that a
        # later class in the MRO declares.
        declared = default if _holds_before(cls, owner, name) else _UNSET
        options, item_options = _option_names(declared, shared_uses.get(name))
        check_annotation(owner.__name__, name, checked, options, item_options)
        if isinstance(default, FieldInfo):
            refuse_pydantic_default(owner.__name__, name, annotation)


def _as_written(annotation: Any, shared_use: _SharedUse | None) -> Any:
    """Return the annotation of a field before its shared types were expanded."""
    # The expansion drops the ``type`` statement, whose module gives its quoted
    # names their meaning.
    return annotation if shared_use is None else shared_use.written


def _holds_before(cls: type, owner: type, name: str) -> bool:
    """Return whether ``owner``, or a class before it in the MRO of ``cls``, holds a value for ``name``."""
    up_to_owner = cls.__mro__[: cls.__mro__.index(owner) + 1]
    return any(name in vars(held) for held in up_to_owner)


def _option_names(
    default: Any, shared_use: _SharedUse | None
) -> tuple[set[str], set[str]]:
    """Return the names of the options set on a field, and of those set on its item's shared type."""
    options = set(default.options if isinstance(default, _FieldDeclaration) else ())
    if shared_use is None:
        return options, set()
    return options | shared_use.option_names(), shared_use.item_option_names()


def _check_element_reference(
    cls: type, owner: type, name: str, annotation: Any, reader: _AnnotationReader
) -> Any:
    """Return ``annotation`` with its quoted names resolved, and raise when it names an entity or aggregate ``cls`` cannot hold."""
    # A quoted item, such as ``list["Item"]``, is judged once it resolves.
    resolved = _resolve_strings(annotation, reader)
    checked = annotation if resolved is _UNRESOLVED else resolved
    check_element_reference(
        owner.__name__, getattr(cls, "element_type", None), name, checked
    )
    return checked


def _check_beside(
    cls: type, owner: type, name: str, annotation: Any, reader: _AnnotationReader
) -> None:
    """Raise when the annotation beside a field declaration, such as ``FieldSpec(str)``, or the value of a ``type`` statement in it, names an entity or aggregate ``cls`` cannot hold.

    The annotation, and the value of each statement, is judged on its own. A
    value that does not evaluate passes. When one quoted name does not resolve,
    every quoted name in the same annotation or value passes, and a quoted name
    in the argument list of a ``Callable`` never resolves. A quoted name in the
    base type of a ``NewType`` passes.

    Raises:
        IncorrectUsageError: As ``check_element_reference`` raises.
    """
    seen: set[TypeAliasType] = set()
    parts = [(annotation, reader)]
    # The loop also reads the values it appends to ``parts``.
    for part, part_reader in parts:
        checked = _check_element_reference(cls, owner, name, part, part_reader)
        for alias in _type_statements_in(checked):
            if alias in seen:
                continue
            seen.add(alias)
            value = _alias_value(alias)
            if value is not _UNRESOLVED:
                parts.append((value, reader.inside(alias)))


def _states_a_field_type(name: str, annotation: Any, default: Any) -> bool:
    """Return whether ``annotation`` is a type written beside a ``FieldSpec``, such as ``g: str = FieldSpec(str)``."""
    # The annotation beside a link gives a type checker the type the link
    # reads as. The link's own rules judge its target.
    return (
        isinstance(default, (FieldSpec, _FieldBase))
        and not isinstance(default, (Association, _Reference))
        and not name.startswith("_")
        and annotation is not _UNRESOLVED
        and not isinstance(annotation, (FieldSpec, _FieldBase))
        and not _is_class_variable(annotation, annotation)
    )


def _check_assigned_references(cls: type, assigned: Mapping[str, FieldSpec]) -> None:
    """Raise when a ``FieldSpec``, such as ``FieldSpec(list[Item])`` as the value or the annotation, has a type that holds an entity or aggregate ``cls`` cannot hold."""
    kind = getattr(cls, "element_type", None)
    for name, spec in assigned.items():
        check_element_reference(cls.__name__, kind, name, spec.python_type)


def _is_framework_class(cls: type) -> bool:
    """Return whether ``cls`` itself carries the mark of a class the framework builds."""
    return bool(vars(cls).get(FRAMEWORK_BUILT))


def _skips_legal_check(name: str, annotation: Any, default: Any) -> bool:
    """Return whether an annotation is something other than a type the author wrote.

    A private name, a ``ClassVar``, a name that does not resolve, a field
    declaration such as ``FieldSpec(str)`` in the annotation or as the default, and the ``id`` Protean injects are skipped.
    """
    if name.startswith("_") or annotation is _UNRESOLVED:
        return True
    if _is_class_variable(annotation, annotation):
        return True
    if isinstance(annotation, (FieldSpec, _FieldBase)):
        return True
    if isinstance(default, FieldInfo):
        extra = default.json_schema_extra
        return (
            name == "id"
            and isinstance(extra, dict)
            and bool(extra.get("_auto_generated"))
        )
    return isinstance(default, (FieldSpec, _FieldBase))


def _collection_floors(
    cls: type,
    own_annots: Mapping[str, Any],
    evaluated: Mapping[str, Any],
    field_meta: Mapping[str, FieldSpec],
    reader: _AnnotationReader,
) -> dict[str, Any]:
    """Return a floor of 1 item for each collection annotation that builds no spec and has no default.

    Examples are ``dict[str, Any]`` and ``list[Money]``. A string annotation that
    does not evaluate yet, such as ``list[Line]`` with ``Line`` declared later,
    gets the floor when it names a ``list``, ``set`` or ``dict``. So does a
    string inside a union with ``None``, such as ``Optional["list[Line]"]``. A
    class the framework builds, a ``ClassVar`` and a name that starts with ``_``
    get no floor.
    """
    if vars(cls).get(FRAMEWORK_BUILT):
        return {}
    floors: dict[str, Any] = {}
    namespace = vars(cls)
    for name, annotation in evaluated.items():
        # ``= ...`` declares no default, as it does for Pydantic.
        has_default = name in namespace and namespace[name] is not Ellipsis
        if name in field_meta or has_default or name.startswith("_"):
            continue
        declared = own_annots[name] if annotation is _UNRESOLVED else annotation
        if _declares_collection(declared, reader):
            floors[name] = Annotated[declared, PydanticField(min_length=1)]
    return floors


def _declares_collection(annotation: Any, reader: _AnnotationReader) -> bool:
    """Return whether a field's annotation, with or without ``None``, declares a collection.

    An evaluated annotation declares one when it is a ``list``, a ``set``, a
    ``dict``, or a union of lists and dicts such as ``dict[str, Any] | list[Any]``.
    A string, alone or inside ``Optional``, declares one when it names a single
    ``list``, ``set`` or ``dict``. A ``ClassVar`` declares no field.
    """
    if isinstance(annotation, str):
        return _collection_kind(annotation, reader) is not None
    if _is_class_variable(annotation, annotation):
        return False
    bare = _split_optional(annotation)[0]
    if isinstance(bare, ForwardRef):
        return _collection_kind(bare.__forward_arg__, reader) is not None
    return _is_collection_type(bare)


def _apply_mixin_floors(
    cls: type, own_annots: Mapping[str, Any], pre_validated: set[str]
) -> dict[str, Any]:
    """Give each field that ``cls`` takes from a plain mixin the floors of a declared field.

    A field with a floor becomes a Pydantic ``FieldInfo`` on ``cls``. Pydantic
    rebuilds a field with a default from the mixin's annotation in every
    subclass, so each subclass gets the floors again, with the default its base
    resolved unless the subclass gives another. A string annotation that
    does not evaluate yet gets the floor ``_collection_floors`` gives it.
    ``_mixin_fields`` leaves out the fields that take no floor.

    Returns the annotation of each floored field that ``cls`` copies from
    another base, because the mixin's annotation would replace the field's type.

    Raises:
        IncorrectUsageError: A field with a floor has a mutable or callable
            default, or a default that its validation or its floor refuses.
            A copied field has a ``max_length`` below its floor.
    """
    copied_annots: dict[str, Any] = {}
    for mixin, name, annotation, value in _mixin_fields(cls, own_annots):
        floored = _floored_field(cls, mixin, name, annotation, value)
        if floored is None:
            continue
        _check_floored_maximum(cls, mixin, name, floored)
        _check_floored_default(cls, name, annotation, floored, pre_validated)
        if floored.annotation is not None:
            copied_annots[name] = floored.annotation
        setattr(cls, name, floored)
    return copied_annots


def _mixin_fields(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[tuple[type, str, Any, Any]]:
    """Yield the mixin, name, evaluated annotation and class value of each mixin field that can take a floor."""
    for mixin, annots in _mixin_annotations(cls, own_annots, include_held=True):
        if _is_framework_class(mixin):
            continue
        reader = _AnnotationReader(mixin, annots)
        for name, raw in annots.items():
            value = _class_value(cls, name)
            if not _can_take_mixin_floor(cls, name, value):
                continue
            annotation = _mixin_annotation(raw, reader)
            if not _skips_legal_check(name, annotation, value):
                yield mixin, name, annotation, _resolved_default(cls, name, value)


def _resolved_default(cls: type, name: str, value: Any) -> Any:
    """Return the default a base's field already took in place of the class value ``value``, or ``value``."""
    holder = next((held for held in cls.__mro__ if name in vars(held)), None)
    if holder is None:
        return value
    # Pydantic removes a field's default from the class that declares it, so the
    # MRO shows the mixin's value even when a base replaced it.
    for base in cls.__bases__:
        fields: Mapping[str, FieldInfo] = getattr(base, "model_fields", {})
        if name in fields and issubclass(base, holder):
            return fields[name].default
    return value


def _can_take_mixin_floor(cls: type, name: str, value: Any) -> bool:
    """Return whether the name and class value of a mixin annotation allow a floor.

    A private name and a descriptor return ``False``. So does the ``id`` of an
    aggregate, an entity or a projection, because a field with that name on the
    class itself must be its identifier.
    """
    if name.startswith("_"):
        return False
    if name == "id" and getattr(cls, "element_type", None) in _IDENTIFIED_ELEMENTS:
        return False
    return not _is_descriptor(value)


def _mixin_annotation(raw: Any, reader: _AnnotationReader) -> Any:
    """Return the evaluated annotation.

    A string, alone or inside ``Optional``, that names a collection of a class
    declared later comes back as the same kind of collection of ``Any``.
    """
    annotation = _resolve_nested(reader.evaluate(raw), reader)
    declared = raw if annotation is _UNRESOLVED else _split_optional(annotation)[0]
    if isinstance(declared, ForwardRef):
        declared = declared.__forward_arg__
    if not isinstance(declared, str):
        return annotation
    kind = _collection_kind(declared, reader)
    if kind is None:
        return annotation
    return dict[str, Any] if kind is dict else types.GenericAlias(kind, (Any,))


def _mixin_floors(annotation: Any, has_default: bool) -> tuple[int | None, Any]:
    """Return the minimum length a bare annotation gives, and its type with an item floor.

    Each is ``None`` when the annotation gives no such floor.
    """
    python_type, accepts_none = _split_optional(annotation)
    is_collection = _is_collection_type(python_type)
    if not _has_factory_type(python_type):
        return (1 if is_collection and not has_default else None), None
    spec = _spec_from_annotation(annotation, _UNSET, None)
    min_length = None if is_collection and has_default else _effective_min_length(spec)
    if not _has_item_floor(spec):
        return min_length, None
    item_type = _with_item_floor(spec)
    return min_length, item_type | None if accepts_none else item_type


def _floored_field(
    cls: type, mixin: type, name: str, annotation: Any, value: Any
) -> FieldInfo | None:
    """Return the Pydantic field with the floors of the mixin's annotation, or ``None`` for no floor to add.

    The field's ``annotation`` is set only on a copy of another base's field.
    """
    if value is _UNSET:
        # With no value on the class, Pydantic copies the field of the first
        # base that has it.
        for base in cls.__bases__:
            fields: Mapping[str, FieldInfo] = getattr(base, "model_fields", {})
            if name in fields:
                # A base that holds the mixin already added the floors.
                held = issubclass(base, mixin)
                return None if held else _floored_copy(annotation, fields[name])
    has_default = value is not _UNSET and value is not Ellipsis
    min_length, item_type = _mixin_floors(annotation, has_default)
    if min_length is None and item_type is None:
        return None
    options: dict[str, Any] = {"min_length": min_length}
    if has_default:
        options["default"] = value
    info: FieldInfo = PydanticField(**options)
    if item_type is not None:
        info.metadata.append(_ItemFloor(item_type))
    return info


def _floored_copy(annotation: Any, copied: FieldInfo) -> FieldInfo | None:
    """Return a copy of another base's field with the floors of the mixin's ``annotation``, or ``None`` when it adds none.

    The copy keeps the field's type, default and other constraints. A ``str``
    floor applies to a ``str`` field, with or without ``choices``. A collection
    floor applies to the same kind of collection, whatever its item type, and an
    item floor only to the same item type.
    """
    min_length, item_type = _mixin_floors(annotation, not copied.is_required())
    python_type = _split_optional(annotation)[0]
    copied_type, accepts_none = _split_optional(copied.annotation)
    if _floor_type(copied_type) is not _floor_type(python_type):
        return None
    metadata = list(copied.metadata)
    if min_length is not None and not any(
        isinstance(item, MinLen) and item.min_length >= min_length for item in metadata
    ):
        # The floor goes before the field's validators, so Pydantic applies it to
        # the type and the error counts characters for a ``str``.
        rest = [item for item in metadata if not isinstance(item, MinLen)]
        metadata = [MinLen(min_length), *_with_sanitized_floor(rest, min_length)]
    if (
        item_type is not None
        and copied_type == python_type
        and _item_floor(copied) is None
    ):
        item_type = _split_optional(item_type)[0]
        metadata.append(_ItemFloor(item_type | None if accepts_none else item_type))
    if metadata == copied.metadata:
        return None
    floored = copy.copy(copied)
    floored.metadata = metadata
    return floored


def _floor_type(python_type: Any) -> Any:
    """Return what two types must share for a floor to pass from one to the other.

    A ``Literal`` of strings gives ``str``, and a collection gives its class. A
    union of lists and dicts gives ``Union``, and any other union gives itself.
    """
    origin = get_origin(python_type)
    if origin is types.UnionType or origin is Union:
        return Union if _is_collection_type(python_type) else python_type
    if origin is Literal and all(isinstance(c, str) for c in get_args(python_type)):
        return str
    return origin or python_type


def _with_sanitized_floor(metadata: list[Any], min_length: int) -> list[Any]:
    """Return ``metadata`` with ``min_length`` as the minimum its sanitizer checks."""
    return [
        AfterValidator(replace(item.func, min_length=min_length))
        if isinstance(item, AfterValidator) and isinstance(item.func, _Sanitizer)
        else item
        for item in metadata
    ]


def _check_floored_maximum(
    cls: type, mixin: type, name: str, floored: FieldInfo
) -> None:
    """Raise when a mixin field's ``max_length`` is below its floor."""
    bounds: list[Any] = []
    for item in floored.metadata:
        # ``StringConstraints(max_length=0)`` and ``Len(0, 0)`` hold their bounds
        # in a group.
        bounds.extend(item if isinstance(item, GroupedMetadata) else [item])
    floor = max((b.min_length for b in bounds if isinstance(b, MinLen)), default=0)
    maximum = min(
        (b.max_length for b in bounds if isinstance(b, MaxLen)), default=floor
    )
    if maximum < floor:
        raise IncorrectUsageError(
            f"Field `{name}` of `{cls.__name__}` has a `max_length` of {maximum} "
            f"from a base class, and its annotation on `{mixin.__name__}` refuses "
            f"an empty value. To allow an empty value, declare the field on "
            f"`{cls.__name__}` with `min_length=0`."
        )


def _check_floored_default(
    cls: type,
    name: str,
    annotation: Any,
    floored: FieldInfo,
    pre_validated: set[str],
) -> None:
    """Raise when the default of a mixin field fails the field's validation or its floors."""
    default = floored.default
    if default is PydanticUndefined:
        return
    field_type = annotation if floored.annotation is None else floored.annotation
    validated = (
        _UNSET
        if floored.validate_default is False
        else Annotated[field_type, *floored.metadata]
    )
    declared = _skip_type_check(
        _DeclaredDefault(name, default, validated, _type_name(annotation)),
        pre_validated,
    )
    # Only a ``str`` or a collection of ``str`` has a floor and a default, so the
    # annotation always has a spec.
    spec = _spec_from_annotation(annotation, _UNSET, None)
    _check_empty_default(declared, spec, mixin_user=cls.__name__)
    _check_default(declared, getattr(cls, "model_config", ConfigDict()))


def _item_floor(info: FieldInfo) -> _ItemFloor | None:
    """Return the item floor that a mixin field's metadata holds, if any."""
    return next((item for item in info.metadata if isinstance(item, _ItemFloor)), None)


def _collection_kind(declared: str, reader: _AnnotationReader) -> type | None:
    """Return the ``list``, ``set`` or ``dict`` of some item type that a string annotation names, or ``None``.

    ``list[Line]``, ``list[Line] | None`` and ``Optional[list[Line]]`` name a
    list. So do the quoted form ``"list[Line]"`` and the ``typing`` alias
    ``typing.List[Line]``. ``typing.Set`` and ``typing.Dict`` name a set and a
    dict. The item may name a class that is declared later, so only the outer
    name is evaluated.
    """
    node = _without_quotes_and_none(ast.parse(declared, mode="eval").body, reader)
    if not isinstance(node, ast.Subscript):
        return None
    outer = reader.evaluate(ast.unparse(node.value))
    kind = get_origin(outer) or outer
    return next((known for known in (list, set, dict) if kind is known), None)


def _without_quotes_and_none(node: ast.expr, reader: _AnnotationReader) -> ast.expr:
    """Return ``node`` without its outer quotes and ``None`` arms, at every level of nesting."""
    while True:
        # Quotes and ``None`` can wrap each other in any order, as in
        # ``Optional["Optional['list[Line]']"]``.
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            inner = ast.parse(node.value, mode="eval").body
        else:
            inner = _without_none_arm(node, reader)
        if inner is node:
            return node
        node = inner


def _without_none_arm(node: ast.expr, reader: _AnnotationReader) -> ast.expr:
    """Return ``X`` for ``X | None``, ``Optional[X]`` or ``Union[X, None]``, else ``node``."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        arms = [node.left, node.right]
    elif isinstance(node, ast.Subscript) and reader.evaluate(
        ast.unparse(node.value)
    ) in (Optional, Union):
        arms = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    else:
        return node
    rest = [arm for arm in arms if not _is_none_node(arm, reader)]
    return rest[0] if len(rest) == 1 else node


def _is_none_node(node: ast.expr, reader: _AnnotationReader) -> bool:
    """Return whether ``node`` evaluates to ``None`` or its type, such as ``type(None)``."""
    value = reader.evaluate(ast.unparse(node))
    return value is None or value is type(None)


# Set while a framework site rebuilds an element from values it already holds,
# such as a stored record. Construction is synchronous, so no ``await`` runs
# while the flag is set.
_rebuild_flag: threading.local = threading.local()


@contextlib.contextmanager
def rebuilding(active: bool = True, *, only: object | None = None) -> Iterator[None]:
    """Let every constructor run inside the block take ``init=False`` fields.

    With ``active=False`` the constructors in the block refuse them again. With
    ``only``, a value object that is not initialized yet, the constructor of
    that one object takes them and any other constructor refuses them. The block
    nests, and on exit the flag returns to its earlier value, also when the
    block raises.
    """
    previous = getattr(_rebuild_flag, "active", False)
    _rebuild_flag.active = active if only is None else only
    try:
        yield
    finally:
        _rebuild_flag.active = previous


def is_rebuilding() -> bool:
    """Return whether the current thread runs inside ``rebuilding()`` for every constructor."""
    return getattr(_rebuild_flag, "active", False) is True


def is_rebuilding_instance(element: object) -> bool:
    """Return whether the current thread runs inside ``rebuilding()`` for ``element``."""
    return is_rebuilding() or getattr(_rebuild_flag, "active", False) is element


def refuse_init_false(cls: type, kwargs: Mapping[str, Any]) -> None:
    """Raise when ``kwargs`` names an ``init=False`` field of ``cls``.

    The check ignores ``rebuilding()``. A caller that honours the flag tests it
    first.

    Raises:
        TypeError: A key in ``kwargs`` is an ``init=False`` field of ``cls``.
    """
    specs: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    # A child entity field keeps its rules on its ``_HasMany`` or ``_HasOne``.
    children: Mapping[str, Any] = getattr(cls, "__container_fields__", {})
    refused = [
        name
        for name in kwargs
        if ((spec := specs.get(name)) is not None and not spec.init)
        or not getattr(getattr(children.get(name), "_child_rules", None), "init", True)
    ]
    if refused:
        names = ", ".join(f"`{name}`" for name in refused)
        noun, verb, pronoun = (
            ("fields", "have", "them") if len(refused) > 1 else ("field", "has", "it")
        )
        raise TypeError(
            f"{cls.__name__}() got {noun} {names}, which {verb} `init=False`, "
            f"so the constructor does not take {pronoun}. Leave {pronoun} out. To "
            f"change {pronoun}, assign {pronoun} in a method of the class."
        )


def refuse_time_role_values(cls: type, kwargs: Mapping[str, Any]) -> None:
    """Raise when ``kwargs`` names a time-role field of ``cls``, with any value or ``None``.

    An event-sourced aggregate and its entities call it, because an
    ``@apply`` method sets their time roles. The check ignores
    ``rebuilding()``, so a caller that honours the flag checks
    ``is_rebuilding()`` first.

    Raises:
        TypeError: A key in ``kwargs`` is a time-role field of ``cls``.
    """
    refused = [name for name in time_role_fields(cls) if name in kwargs]
    if refused:
        names = ", ".join(f"`{name}`" for name in refused)
        noun, pronoun = ("fields", "them") if len(refused) > 1 else ("field", "it")
        raise TypeError(
            f"{cls.__name__}() got the time {noun} {names}. An event sets "
            f"the time fields of an event-sourced aggregate and its entities, "
            f"so the constructor does not take {pronoun}. Assign {pronoun} "
            f"inside an `@apply` method."
        )


def fill_time_roles(cls: type, kwargs: dict[str, Any]) -> None:
    """Set each time-role field of ``cls`` that ``kwargs`` leaves out to the clock time.

    Every field gets the one reading of the domain clock. A key in ``kwargs``,
    one holding ``None`` included, is left as it is.
    """
    specs: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    missing = [
        name
        for name, spec in specs.items()
        if spec.time_role is not None and name not in kwargs
    ]
    if missing:
        now = _domain_now()
        for name in missing:
            kwargs[name] = now


def drop_unset_time_roles(cls: type, kwargs: dict[str, Any]) -> None:
    """Remove each time-role key of ``cls`` whose value in ``kwargs`` is ``None``.

    The field then starts unset, as when the caller leaves it out.
    """
    for name in time_role_fields(cls):
        if name in kwargs and kwargs[name] is None:
            del kwargs[name]


def time_role_fields(cls: type, role: TimeRole | None = None) -> list[str]:
    """Return the names of the fields of ``cls`` with the time role ``role``, or with any time role."""
    specs: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    return [
        name
        for name, spec in specs.items()
        if spec.time_role is not None and role in (None, spec.time_role)
    ]


def resolve_fieldspecs(
    cls: type, evaluated_annots: Mapping[str, Any] | None = None
) -> None:
    """Replace the field declarations on ``cls`` with Pydantic annotations.

    Each domain element base class calls it from ``__init_subclass__``. It reads
    ``name: str = field()``, a bare annotation such as ``name: str`` with or
    without a plain default, and the ``FieldSpec`` styles ``name = FieldSpec(str)`` and
    ``name: FieldSpec(str)``. When a field uses both ``FieldSpec`` styles, the
    assignment wins and a warning is emitted. A string annotation is evaluated
    against the class's module and the class body. The specs go to
    ``cls.__protean_field_meta__`` for adapters and reflection. A ``field()``
    declaration whose annotation does not resolve stays on the class, and
    ``Domain.init()`` builds its spec once the names in it resolve.

    A bare annotation of ``str``, ``int``, ``float``, ``bool``, ``Decimal``,
    ``date``, ``datetime``, ``time``, ``timedelta`` or ``bytes``, alone, in a
    ``list`` or ``set`` or as a ``str``-keyed ``dict`` value, with or without
    ``| None``, builds a spec. So does a collection of ``bytes | None``,
    ``datetime | None``, ``time | None`` or ``timedelta | None``. A bare
    annotation with a name that does not resolve here goes to Pydantic, and
    ``Domain.init()`` adds the ``time`` or ``timedelta`` check to it.
    ``Domain.init()`` also adds the check to a ``FieldSpec`` whose type holds a
    string or a ``type`` statement that does not evaluate here, such as
    ``FieldSpec(list["Slot"])``, when the resolved type holds a ``time`` or a
    ``timedelta``. Any other legal annotation goes to Pydantic as written. So do a name that starts
    with ``_``, a ``ClassVar``, a name whose class attribute is a descriptor, and
    every bare annotation of a class the framework builds, such as a fact event.
    A free-form JSON annotation that goes to Pydantic, such as ``dict[str, Any]``,
    gets a check on build and assignment that refuses content that is not JSON. An
    annotation that holds a value object, such as ``list[Address]``, gets a check
    that refuses a dict in place of the value object. So does either one with no
    value or a plain default on a base that is not a Pydantic model, such as a
    plain mixin. When it has no value and a Pydantic base has a field of that name,
    ``cls`` takes the Pydantic base's field as it is. A ``timedelta`` field that
    ``cls`` takes from a base keeps the check of its text, whichever class gives
    its default. Two such fields have no check: a field of a Pydantic model that
    is not a Protean element, and a bare annotation on a plain mixin with a name
    that does not resolve here.

    An annotated ``str`` with no ``| None`` refuses ``""``, and so does each
    item of a ``list[str]`` or ``set[str]``. A ``list``, ``set`` or ``dict``
    field with no default refuses an empty value. ``field(min_length=0)`` sets
    the field's minimum length to 0 and leaves each item's minimum of 1
    character. A default or default factory removes the collection's minimum
    of 1 item.

    A field built from a bare annotation on a plain mixin follows the same rule,
    with two exceptions: the ``id`` of an aggregate, an entity or a projection,
    and a mixin that a Pydantic model outside Protean already inherits. A field
    function on the mixin does not follow it. ``adopt_mixin_declarations`` moves
    a ``field()`` on a mixin to ``cls`` first, so it counts as ``cls``'s own. When the
    mixin gives no value and comes before a base that has the field, the rule
    applies to that base's field, which keeps its type, default and other
    constraints. Both fields must be a ``str``, with or without ``choices``, or
    the same kind of collection. The items of the base's collection get a floor
    only when both item types are the same.

    A plain value over a field inherited from another element replaces only the
    field's default. The value comes from the class body, or from a plain mixin
    or another element class before or after the base in the MRO. A field that a
    Pydantic model outside Protean declares does not follow this rule. A field that
    the base holds as a descriptor, such as ``_HasMany()``, takes no plain value.

    Raises:
        IncorrectUsageError: A ``field()`` declaration has no annotation, or
            an annotation that takes no ``field()``: a ``ClassVar``, an
            ``Annotated[...]``, a field declaration such as ``FieldSpec(str)``, an
            aggregate class, an entity class on an owner other than an
            aggregate or entity, or a name that starts with ``_``. ``build_child_fields``
            has already replaced a child entity annotation on an aggregate or
            entity. A ``field()`` default of
            ``None`` on an annotation that does not accept ``None``. A
            ``field()`` keyword that does not fit the annotated type, two
            bounds on one side, or a ``pattern`` that does not compile. A
            transition map that is not a mapping from each state to a list of
            states, or a state in it that is not a member of the field's
            Enum, or, on a field of kind ``status``, the value of a member. A
            ``max_length`` or ``min_length`` that is not an ``int`` of zero
            or more, or a ``min_length`` above ``max_length``. A ``Decimal``
            field or collection item that sets only one of ``precision`` and
            ``scale``, or a union of several types or a collection that holds
            ``Decimal`` and sets either. In any field
            but a status field, ``choices`` on a type no value has exactly,
            such as a collection, a union or ``Any``, a choice whose type
            is not exactly the field's type, or a ``time`` choice with a
            ``tzinfo``. A field
            declared by its annotation, bare or with ``field()``, has a
            ``list``, ``dict`` or ``set`` default, a function or class as its
            default, or a default that fails the field's validation. A
            ``field(init=False)`` declaration has no default, no default
            factory and no ``| None``. A ``str`` field with no ``| None``
            and no ``min_length`` has the default ``""``. A ``frozen=True``,
            ``init=False`` declaration has no default and no default factory.
            An annotation outside the legal field types, or a Pydantic
            ``Field(...)`` default. An ``error_messages`` key that names no
            check the field declares, a text with a placeholder its key does
            not take or that does not format, or ``error_messages`` on a
            ``content_type``. A ``field()`` call inside an ``Annotated[...]``
            that no ``type`` statement holds. A shared type that holds two
            ``field()`` calls, refers to itself or has a value that raises
            when it is read. A name quoted in a shared type, when the module of
            its ``type`` statement binds it to one class, and the body or module
            of ``cls``, or of the plain mixin that declares the field, binds it
            to another. A field declared with a ``FieldSpec``, such as
            ``FieldSpec(str)``, on a shared type that holds a ``field()`` call. A
            shared type whose ``field()`` passes an option that describes
            one field, such as ``identifier`` or ``default``. A shared type and the
            field, or two nested shared types, that set the same option
            other than ``validators`` and ``error_messages``. A
            ``field(identifier=True)`` or ``auto(identifier=True)`` whose
            annotation accepts ``None`` or is not exactly ``str``, ``int`` or
            ``uuid.UUID``. A ``field(identifier=True)`` that has a
            ``default``. A class outside the legal types whose field and
            shared type together set only one of ``converter`` and
            ``serializer``. Either option on a legal type or with
            ``choices``, or one that is not callable, or is an ``async def``
            or a generator function. A serializer whose return annotation is
            missing, does not evaluate, or is neither a scalar type nor a
            free-form JSON form. A plain value over an inherited field that
            breaks a rule of the field, or that replaces the value of a
            ``timestamp()`` field, or of a ``_Reference()``,
            ``_HasOne()`` or ``_HasMany()`` field of an entity or a projection. A
            ``list``, ``dict`` or ``set`` in the class body over an inherited
            field. A plain value other than ``...`` over an inherited
            ``field(identifier=True)`` or ``auto(identifier=True)``.
            A refused annotation raises before any check on its ``field()``
            call.
    """
    own_annots = inspect.get_annotations(cls)
    body_values = {name: vars(cls).get(name, _UNSET) for name in own_annots}
    reader = _AnnotationReader(cls, own_annots)
    # An annotation evaluates once, so a caller that already evaluated some
    # passes them in.
    known = evaluated_annots or {}
    evaluated = {
        name: known[name]
        if name in known
        else _resolve_nested(reader.evaluate(value), reader)
        for name, value in own_annots.items()
    }
    evaluated, shared_uses = _expand_shared_types(cls, evaluated)
    _check_quoted_names(cls, shared_uses)
    # The legal-type check runs before the ``field()`` checks, so a refused
    # annotation raises its own message whatever its default.
    _check_legal_annotations(cls, evaluated, reader, shared_uses)
    shared_specs = _specs_from_shared_types(cls, evaluated, shared_uses)
    assigned, deferred = _specs_from_namespace(cls, evaluated, shared_specs)
    annotated, plain_defaults = _specs_from_annotations(cls, evaluated, assigned)
    # The legal-type check skipped a ``FieldSpec`` written as the annotation.
    declared = {
        name: spec for name, spec in annotated.items() if spec is evaluated[name]
    }
    _check_assigned_references(cls, {**assigned, **declared})
    field_meta = {**assigned, **annotated}
    _name_shared_types(cls, field_meta, shared_uses)
    for name, spec in field_meta.items():
        _check_transition_states(cls.__name__, name, spec)
        _check_counts(cls.__name__, name, spec)
        _check_decimal_digits(cls.__name__, name, spec)
        _check_choice_types(cls.__name__, name, spec)
        _check_error_messages(cls.__name__, name, spec)
    replaced = _replace_inherited_defaults(cls, own_annots)
    body_names = set(vars(cls))
    # The floors come first, so an empty default on a mixin field raises the
    # error that names the element class.
    copied_annots = _apply_mixin_floors(
        cls,
        {**own_annots, **dict.fromkeys(replaced.holders)},
        _fields_with_input_validators(cls),
    )
    _check_defaults(
        cls,
        {**own_annots, **copied_annots, **dict.fromkeys(replaced.holders)},
        evaluated,
        field_meta,
        reader,
    )
    for name, spec in field_meta.items():
        _check_frozen_init_false(cls.__name__, name, spec)
        _check_init_false(cls.__name__, name, spec)

    resolved_annots = {**own_annots, **copied_annots, **replaced.annotations}
    # A shared type whose base needs no spec still reaches Pydantic expanded.
    resolved_annots.update({name: evaluated[name] for name in shared_uses})
    for name, spec in field_meta.items():
        resolved_annots[name] = spec.resolve_annotated()
    floors = _collection_floors(cls, own_annots, evaluated, field_meta, reader)
    resolved_annots.update(floors)
    for name, json_check in _free_form_json_checks(evaluated, field_meta):
        resolved_annots[name] = Annotated[floors.get(name, evaluated[name]), json_check]
    for name in _names_that_refuse_dicts(own_annots, evaluated, field_meta):
        resolved_annots[name] = refuse_dicts(resolved_annots[name])

    # Pydantic reads a class attribute as a field default. The spec carries the
    # default, so the declarations and plain defaults leave the namespace.
    for name in [*assigned, *plain_defaults]:
        with contextlib.suppress(AttributeError):
            delattr(cls, name)
    # Assignment-style overrides join the annotations above. Publish them
    # before inherited declarations are collected so they block the parent's
    # deferred ``field()`` just as an annotated override does.
    cls.__annotations__ = resolved_annots
    if replaced.holders:
        setattr(cls, _REPLACED_DEFAULTS, replaced.holders)
    _defer_declarations(cls, deferred, replaced.deferred)
    bare = {
        name
        for name, annotation in evaluated.items()
        if not _is_class_variable(annotation, own_annots[name])
    }
    _hide_mixin_values(
        cls,
        bare,
        {*assigned, *declared, *plain_defaults, *deferred},
    )
    waiting = {
        name: annotation
        for name, annotation in evaluated.items()
        if name not in field_meta and name not in deferred
    }
    _record_unresolved_fields(cls, waiting, replaced.unresolved)
    late = {
        name: _LateDeclaration(
            own_annots[name],
            body_values[name],
            vars(cls).get(_ADOPTED_FROM, {}).get(name, cls),
        )
        for name, annotation in evaluated.items()
        if name not in field_meta
        and (annotation is _UNRESOLVED or _holds_string(annotation))
    }
    _record_late_fields(cls, late, {*own_annots, *field_meta})
    _add_mixin_checks(cls, resolved_annots, body_names)
    _add_timedelta_checks(cls, resolved_annots, body_names)

    # A plain annotation overrides an inherited field, so the parent's spec
    # no longer describes it.
    overridden = {name for name in own_annots if name not in field_meta}
    inherited = {k: v for k, v in _inherited_specs(cls).items() if k not in overridden}
    specs = {**inherited, **replaced.specs, **field_meta}
    if specs != getattr(cls, "__protean_field_meta__", {}):
        setattr(cls, "__protean_field_meta__", specs)


def _inherited_specs(cls: type) -> dict[str, FieldSpec]:
    """Return the spec of each field of the bases of ``cls``, from the base whose field Pydantic copies."""
    specs: dict[str, FieldSpec] = dict(getattr(cls, "__protean_field_meta__", {}))
    for name, base in inherited_field_bases(cls.__bases__).items():
        if not takes_plain_default(cls.__mro__[1:], base, name):
            continue
        spec = getattr(base, "__protean_field_meta__", {}).get(name)
        if spec is None:
            specs.pop(name, None)
        else:
            specs[name] = spec
    return specs


def _record_unresolved_fields(
    cls: type, evaluated: Mapping[str, Any], inherited: set[str]
) -> None:
    """Store the names of the fields whose annotation ``Domain.init()`` resolves.

    ``inherited`` is ``_ReplacedDefaults.unresolved``.
    """
    if vars(cls).get(FRAMEWORK_BUILT):
        return
    unresolved = {
        name
        for name, annotation in evaluated.items()
        if annotation is _UNRESOLVED or _holds_string(annotation)
    }
    unresolved |= inherited
    if unresolved:
        setattr(cls, _UNRESOLVED_FIELDS, unresolved)


def _record_late_fields(
    cls: type, late: dict[str, _LateDeclaration], declared: set[str]
) -> None:
    """Store the declarations in ``late``, and the names of the fields that wait for ``Domain.init()``.

    ``declared`` names the fields that the class body declares.
    """
    # ``Domain.close()`` puts back only the attributes that the class had before
    # its registration.
    setattr(cls, _BUILT_AT_INIT, frozenset())
    if vars(cls).get(FRAMEWORK_BUILT):
        return
    waiting = set(late)
    for name in {
        name for base in cls.__mro__[1:] for name in vars(base).get(_WAITING_FIELDS, ())
    }:
        if name in declared:
            continue
        source = _base_of_field(cls, name)
        if source is not None and _waits_for_init(source, name):
            waiting.add(name)
    if late:
        setattr(cls, _LATE_DECLARATIONS, late)
    if waiting:
        setattr(cls, _WAITING_FIELDS, waiting)


def _free_form_json_checks(
    evaluated: Mapping[str, Any], field_meta: Mapping[str, FieldSpec]
) -> Iterator[tuple[str, BeforeValidator]]:
    """Yield each free-form JSON annotation that goes to Pydantic, with its check."""
    for name, annotation in evaluated.items():
        if name in field_meta or name.startswith("_"):
            continue
        json_check = _free_form_json_validator(annotation)
        if json_check is not None:
            yield name, json_check


def _names_that_refuse_dicts(
    raw: Mapping[str, Any],
    evaluated: Mapping[str, Any],
    field_meta: Mapping[str, FieldSpec],
) -> Iterator[str]:
    """Yield each field with no spec whose annotation holds a value object, or a name that does not resolve yet."""
    for name, annotation in evaluated.items():
        if (
            name in field_meta
            or name.startswith("_")
            or _is_class_variable(annotation, raw[name])
        ):
            continue
        if (
            annotation is _UNRESOLVED
            or _holds_string(annotation)
            or holds_value_object(annotation)
        ):
            yield name


def _add_mixin_checks(
    cls: type, own_annots: Mapping[str, Any], body_names: set[str]
) -> None:
    """Add the checks of a bare annotation to the fields ``cls`` takes from plain mixins.

    A free-form JSON field gets the JSON content check. A field that holds a value
    object gets the check that refuses a dict. A field that the mixin declares
    with a ``FieldSpec`` gets no check. Neither does a ``field()`` on a mixin
    that a Pydantic base already holds, nor a name in ``body_names``, the names
    that ``cls`` already holds.
    """
    for mixin, mixin_annots in _plain_base_annotations(cls, own_annots):
        reader = _AnnotationReader(mixin, mixin_annots)
        evaluated = {
            name: _resolve_nested(reader.evaluate(raw), reader)
            for name, raw in mixin_annots.items()
        }
        checks: dict[str, Any] = dict(_free_form_json_checks(evaluated, {}))
        for name in _names_that_refuse_dicts(mixin_annots, evaluated, {}):
            checks[name] = _RefusesDict()
        for name, check in checks.items():
            # The class body's own value stays for Pydantic, which refuses a plain
            # value with no annotation and reads a property as the field's default.
            if name not in body_names:
                _add_mixin_check(cls, name, check)


def _add_mixin_check(cls: type, name: str, check: Any) -> None:
    holder = _value_holder(cls, name)
    if holder is not None and isinstance(
        vars(holder)[name], (FieldSpec, _FieldBase, _FieldDeclaration)
    ):
        return
    info = _rebuilt_field(cls, name)
    if info is not None:
        info.metadata = [*info.metadata, check]
        setattr(cls, name, info)


def _value_holder(cls: type, name: str) -> type | None:
    """Return the first class in the MRO of ``cls`` whose body holds ``name``."""
    return next((base for base in cls.__mro__ if name in vars(base)), None)


def _rebuilt_field(cls: type, name: str) -> FieldInfo | None:
    """Return the ``FieldInfo`` that keeps the default of a field ``cls`` does not annotate.

    A check goes on a class attribute because an annotation on ``cls`` makes
    Pydantic warn that the field shadows the mixin's default. A subclass adds the
    check again: with a default in the MRO, Pydantic rebuilds the field from the
    annotation and drops the parent field's metadata.

    Returns ``None`` when Pydantic copies the field of a Pydantic base, which
    holds the checks of its own declaration.
    """
    # Pydantic reads the default with ``getattr``, which runs a descriptor, and
    # skips a deprecated method of ``BaseModel``, such as ``schema``.
    default: Any = (
        _UNSET
        if _value_holder(cls, name) in (None, BaseModel)
        else getattr(cls, name, _UNSET)
    )
    if default is _UNSET:
        if any(name in getattr(base, "model_fields", {}) for base in cls.__bases__):
            return None
        info: FieldInfo = PydanticField()
    elif isinstance(default, FieldInfo):
        # The mixin's own object stays unchanged for the other classes that use it.
        info = copy.copy(default)
    else:
        info = PydanticField(default=default)
    return info


def _add_timedelta_checks(
    cls: type, own_annots: Mapping[str, Any], body_names: set[str]
) -> None:
    """Add the check of ``timedelta`` text to the fields that ``cls`` takes from a base and Pydantic rebuilds.

    A field gets no check when its annotation does not resolve yet, or when it
    comes from a Pydantic model that is not a Protean element.

    ``body_names`` holds the names that ``cls`` held before Protean added any.

    Raises:
        IncorrectUsageError: The field rejects its default.
    """
    for declarer, name, annotation in _inherited_annotations(cls, own_annots):
        read = _timedelta_reader(annotation)
        if read is None or _keeps_its_field(cls, declarer, name, body_names):
            continue
        info = _rebuilt_field(cls, name)
        if info is None:
            continue
        info.metadata = [*info.metadata, BeforeValidator(read)]
        setattr(cls, name, info)
        _check_rebuilt_default(cls, name, annotation, info)


def _inherited_annotations(
    cls: type, own_annots: Mapping[str, Any]
) -> Iterator[tuple[type, str, Any]]:
    """Yield the class, name and evaluated annotation that declare each field ``cls`` does not annotate.

    A field of a Pydantic model that is not a Protean element is left out, and so
    is a field that such a model takes from a plain mixin.
    """
    declared = set(own_annots)
    for base in cls.__mro__[1:]:
        annots = inspect.get_annotations(base)
        names = [n for n in annots if n not in declared and not n.startswith("_")]
        declared.update(annots)
        if issubclass(base, Element):
            # Pydantic reads the type from the base's field.
            fields: Mapping[str, FieldInfo] = getattr(base, "model_fields", {})
            for name in names:
                if name in fields:
                    yield base, name, fields[name].annotation
        elif not issubclass(base, BaseModel) and not _comes_from_outside_model(
            cls, base
        ):
            yield from _evaluated_annotations(base, names)


def _evaluated_annotations(
    mixin: type, names: list[str]
) -> Iterator[tuple[type, str, Any]]:
    """Yield ``mixin``, the name and the evaluated annotation of each of ``names``."""
    annots = inspect.get_annotations(mixin)
    reader = _AnnotationReader(mixin, annots)
    for name in names:
        yield mixin, name, _resolve_nested(reader.evaluate(annots[name]), reader)


def _comes_from_outside_model(cls: type, mixin: type) -> bool:
    """Return whether ``cls`` takes the fields of ``mixin`` from a Pydantic model that is not a Protean element."""
    # The nearest model that inherits the mixin supplies its fields. An element
    # there can itself take them from an outside model.
    supplier = next(
        (
            base
            for base in cls.__mro__[1:]
            if issubclass(base, BaseModel) and issubclass(base, mixin)
        ),
        None,
    )
    return supplier is not None and any(
        issubclass(base, BaseModel)
        and not issubclass(base, Element)
        and issubclass(base, mixin)
        for base in supplier.__mro__
    )


def _keeps_its_field(
    cls: type, declarer: type, name: str, body_names: set[str]
) -> bool:
    """Return whether a check must leave the class attribute ``name`` as it is."""
    # Pydantic reads text or a property in the class body as the field's default.
    # It refuses any other plain value with no annotation, in its own words.
    if name in body_names:
        return not isinstance(vars(cls)[name], (str, property))
    holder = _value_holder(cls, name)
    if holder is None:
        return False
    value = vars(holder)[name]
    # A ``field()`` of a class that does not declare the field counts as no value.
    return isinstance(value, (FieldSpec, _FieldBase)) or (
        isinstance(value, _FieldDeclaration) and holder is declarer
    )


def _check_rebuilt_default(
    cls: type, name: str, annotation: Any, info: FieldInfo
) -> None:
    """Raise when the field ``info`` rejects its default.

    Raises:
        IncorrectUsageError: The field rejects its default.
    """
    if vars(cls).get(FRAMEWORK_BUILT) or not is_plain_value(info.default):
        return
    default, validated = _plain_default(info, annotation)
    if default is _UNSET:
        return
    declared = _DeclaredDefault(name, default, validated, _type_name(annotation))
    _check_default(
        _skip_type_check(declared, _fields_with_input_validators(cls)),
        getattr(cls, "model_config", ConfigDict()),
        # ``_check_defaults`` refused a mutable value in the class body.
        allow_mutable=True,
    )


def _is_datetime_list(tp: Any) -> bool:
    args = get_args(tp)
    if get_origin(tp) is not list or len(args) != 1:
        return False
    element = args[0]
    return (
        element is _dt.datetime
        or _is_datetime_literal(element)
        or _is_datetime_list(element)
    )


def _is_datetime_literal(tp: Any) -> bool:
    """Return whether ``tp`` is a ``Literal`` of datetimes, a ``DateTime`` element with ``choices``."""
    args = get_args(tp)
    return (
        get_origin(tp) is Literal
        and bool(args)
        and all(isinstance(arg, _dt.datetime) for arg in args)
    )


def _numeric_list_depth(tp: Any) -> int:
    """Return how many lists deep ``tp`` nests before an ``int`` or ``float`` element.

    Returns 0 when ``tp`` is not a list of numbers. An element declared with
    ``choices`` resolves to a ``Literal`` of numbers and counts as numeric.
    """
    args = get_args(tp)
    if get_origin(tp) is not list or len(args) != 1:
        return 0
    element = args[0]
    if element is int or element is float or _is_numeric_literal(element):
        return 1
    inner = _numeric_list_depth(element)
    return inner + 1 if inner else 0


def _is_numeric_literal(tp: Any) -> bool:
    values = get_args(tp)
    return (
        get_origin(tp) is Literal
        and bool(values)
        and all(type(value) in (int, float) for value in values)
    )


def _stored_choice_validators(spec: FieldSpec) -> list[Any]:
    """Return the before-validators that turn a choice's text or Enum value back into the choice.

    A ``choices`` field checks a ``Literal`` of its choices. The ``Literal``
    refuses the text of every type but ``str``, and the value of a member whose
    Enum subclasses neither ``int`` nor ``str``.
    """
    # ``datetime`` and ``bytes`` fields read text with or without ``choices``, so
    # ``_type_coercion_validators`` adds their readers.
    if spec.choices is None or spec.python_type in (_dt.datetime, bytes):
        return []
    # A spec resolved outside a class can hold choices of a type other than
    # ``python_type``. A reader for ``python_type`` would turn a valid value into
    # one that matches no choice.
    choices = _choice_values(spec.choices, spec.python_type)
    if any(type(choice) is not spec.python_type for choice in choices):
        return []
    reader = _choice_reader(spec.python_type)
    return [BeforeValidator(reader)] if reader else []


def _item_choice_validators(spec: FieldSpec) -> list[Any]:
    """Return the before-validator that reads the items of a list field annotated with a ``Literal`` item type.

    Returns an empty list when ``_literal_reader`` has no reader for the type of the
    list, such as ``list[date]`` or ``list[Literal["a"]]``. Returns one too when no
    ``content_type`` declares ``choices``, and for ``status`` or datetime items. The
    ``content_type`` of an inner ``FieldSpec(list[...])`` counts.
    """
    content = _innermost_content(spec)
    if (
        content is None
        or content.choices is None
        # A field of kind ``status`` refuses the text of a value that is no ``str``.
        or content.field_kind == "status"
        # ``_datetime_validators`` adds the reader of these items.
        or _is_datetime_list(spec.python_type)
    ):
        return []
    # The validator goes on the list, because adapters and the IR read the
    # element type and expect a plain ``Literal``.
    reader = _literal_reader(spec.python_type)
    return [BeforeValidator(reader)] if reader else []


def _innermost_content(spec: FieldSpec) -> FieldSpec | None:
    """Return the ``FieldSpec`` that declares the items of a list field, through each inner ``FieldSpec(list[...])``."""
    content = spec.content_type
    while isinstance(content, FieldSpec) and get_origin(content.python_type) is list:
        content = content.content_type
    return content if isinstance(content, FieldSpec) else None


def _status_items_refuse_text(spec: FieldSpec) -> bool:
    """Return whether ``spec`` is a list field of ``status`` items that takes no text for a value that is no ``str``.

    Returns ``False`` for ``status`` items over UTC-aware datetimes, because
    ``_datetime_validators`` reads their text.
    """
    content = _innermost_content(spec)
    if content is None or content.field_kind != "status":
        return False
    return not all(
        isinstance(choice, _dt.datetime) and choice.utcoffset() is not None
        for choice in _choice_values(content.choices, content.python_type)
    )


type _ChoiceReader = Callable[[Any, ValidationInfo], Any]


def _literal_reader(annotation: Any) -> _ChoiceReader | None:
    """Return the reader that turns text or an Enum value into a choice of a ``Literal``.

    ``annotation`` is the resolved type of a ``choices`` field, or a ``list`` of
    such a type at any depth, each with or without ``| None``. For a list, the
    reader reads each item. Returns ``None`` for any other annotation, for
    choices of mixed types, and for a type that needs no reader here, such as
    ``str`` or ``time``.
    """
    tp = _split_optional(annotation)[0]
    if get_origin(tp) is list:
        # A ``set`` or ``dict`` holds choices only through a shared type, and the
        # shared type carries its own reader.
        read = _literal_reader(get_args(tp)[0])
        return functools.partial(_read_choice_items, read) if read else None
    if get_origin(tp) is not Literal:
        return None
    # The exact type, because a ``datetime`` is also a ``date``.
    choice_types = {type(choice) for choice in get_args(tp)}
    return _choice_reader(choice_types.pop()) if len(choice_types) == 1 else None


def _read_choice_items(read: _ChoiceReader, v: Any, info: ValidationInfo) -> Any:
    """Apply ``read`` to each item of an iterable Pydantic accepts as a list.

    The items of a list come back as a list, and those of any other iterable as
    a generator. Any other value is returned unchanged.
    """
    if not _is_list_input(v):
        return v
    # A strict model refuses any iterable but a list for a ``list`` field.
    if isinstance(v, list):
        return [read(item, info) for item in v]
    # Pydantic walks the generator, so it reports an error that the iterable
    # raises and stops at ``max_length``.
    return _each_choice_item(read, v, info)


def _each_choice_item(
    read: _ChoiceReader, items: Iterable[Any], info: ValidationInfo
) -> Iterator[Any]:
    for item in items:
        yield read(item, info)


def _choice_reader(choice_type: type) -> _ChoiceReader | None:
    if _is_enum_class(choice_type):
        return functools.partial(_enum_member, choice_type, TypeAdapter(choice_type))
    return _CHOICE_READERS.get(choice_type)


def _read_text(adapter: TypeAdapter[Any], v: Any) -> Any:
    """Return the value that the text ``v`` spells, or ``v`` when it is no such text."""
    if not isinstance(v, str):
        return v
    try:
        return adapter.validate_python(v)
    except PydanticValidationError:
        return v


def _read_text_unless_strict(
    adapter: TypeAdapter[Any], v: Any, info: ValidationInfo
) -> Any:
    """Return what :func:`_read_text` returns, or ``v`` when the model is strict."""
    return v if _is_strict(info) else _read_text(adapter, v)


def _read_on_any_model(
    read: Callable[[Any], Any], v: Any, _info: ValidationInfo
) -> Any:
    """Return ``read(v)``, on a strict model too."""
    return read(v)


def _read_checked_text_unless_strict(
    check: Callable[[Any], Any], adapter: TypeAdapter[Any], v: Any, info: ValidationInfo
) -> Any:
    """Return what :func:`_read_text` returns for ``check(v)``, or ``v`` when the model is strict."""
    return v if _is_strict(info) else _read_text(adapter, check(v))


def _is_strict(info: ValidationInfo) -> bool:
    return bool(info.config and info.config.get("strict"))


def _enum_member(
    enum_cls: type[Enum], adapter: TypeAdapter[Any], v: Any, info: ValidationInfo
) -> Any:
    """Return the member of ``enum_cls`` that ``v`` gives, or ``v`` when it gives none.

    ``v`` is a member, a member's value, or, unless the model is strict, the text
    of a value when ``enum_cls`` subclasses ``int``. ``None`` gives no member.
    """
    # An optional field holds ``None``. ``enum_cls(None)`` would call the Enum's
    # ``_missing_``, which can return a member in its place.
    if v is None or isinstance(v, enum_cls):
        return v
    # ``enum_cls("1")`` would call ``_missing_`` before anything parses the text.
    if isinstance(v, str) and not _is_strict(info):
        return _read_text(adapter, v)
    # A strict model also reads a member's value, because a store returns the value.
    try:
        return enum_cls(v)
    except ValueError:
        return v


def _base64_reader(python_type: Any) -> Callable[[Any], Any] | None:
    """Return the base64 reader for a ``bytes`` type, or ``None`` for any other type.

    The types are ``bytes``, ``list[bytes]``, ``set[bytes]`` and a ``dict``
    with ``bytes`` values, each with or without ``| None``.
    """
    return _text_reader(python_type, bytes, _decode_base64)


def _isoformat_reader(python_type: Any) -> Callable[[Any], Any] | None:
    """Return the ``isoformat()`` text reader for a ``datetime`` type, or ``None`` for any other type.

    The types are ``datetime``, ``list[datetime]``, ``set[datetime]`` and a
    ``dict`` with ``datetime`` values, each with or without ``| None`` on the
    type and on the item.
    """
    return _text_reader(python_type, _dt.datetime, _read_isoformat)


def _text_reader(
    python_type: Any, value_type: type, read: Callable[[Any], Any]
) -> Callable[[Any], Any] | None:
    """Return ``read`` in the form that fits where ``python_type`` holds ``value_type``.

    A ``list`` or ``set`` type applies ``read`` to each item, and a ``dict``
    type to each value. A type that does not hold ``value_type`` gives ``None``.
    """
    tp = _split_optional(python_type)[0]
    if tp is value_type:
        return read
    return _container_reader(
        tp, lambda item: read if _split_optional(item)[0] is value_type else None
    )


def _datetime_reader(
    python_type: Any, read: Callable[[Any], Any]
) -> Callable[[Any], Any] | None:
    """Return ``read`` in the form that fits where ``python_type`` holds ``datetime``, at any depth.

    The collections are ``list``, ``set`` and ``dict``, each with or without
    ``| None``. A type that does not hold ``datetime`` gives ``None``.
    """
    tp = _split_optional(python_type)[0]
    if tp is _dt.datetime:
        return read
    return _container_reader(tp, lambda item: _datetime_reader(item, read))


def _container_reader(
    tp: Any, reader_of: Callable[[Any], Callable[[Any], Any] | None]
) -> Callable[[Any], Any] | None:
    """Return a reader that applies the item type's reader to each item of a ``list`` or ``set``, or each value of a ``dict``.

    Returns ``None`` when ``tp`` is another type, or ``reader_of`` gives no
    reader for its item type.
    """
    args = get_args(tp)
    origin = get_origin(tp)
    if origin is list and len(args) == 1:
        walk = _read_each
    elif origin is set and len(args) == 1:
        walk = _read_set
    elif origin is dict and len(args) == 2:
        walk = _read_values
    else:
        return None
    read = reader_of(args[-1])
    return functools.partial(walk, read) if read else None


def _decode_base64(v: Any) -> Any:
    """Return the bytes a string spells in strict standard base64.

    Any other value is returned unchanged, so Pydantic checks it.
    """
    if not isinstance(v, str):
        return v
    try:
        return base64.b64decode(v, validate=True)
    except ValueError as exc:
        # This catches ``binascii.Error``, a ``ValueError`` subclass, and the
        # plain ``ValueError`` that text with a non-ASCII character raises.
        # Pydantic's own base64 check gives this text.
        raise PydanticCustomError(
            "base64_decode", "Base64 decoding error: '{error}'", {"error": str(exc)}
        ) from exc


# A ``time`` field reads its text with ``read_naive_time``.
_CHOICE_READERS: dict[type, _ChoiceReader] = {
    int: functools.partial(_read_text_unless_strict, TypeAdapter(int)),
    float: functools.partial(_read_text_unless_strict, TypeAdapter(float)),
    bool: functools.partial(_read_text_unless_strict, TypeAdapter(bool)),
    _dt.date: functools.partial(_read_text_unless_strict, TypeAdapter(_dt.date)),
    _dt.timedelta: functools.partial(
        _read_checked_text_unless_strict, refuse_ambiguous_timedelta, TIMEDELTA_ADAPTER
    ),
    decimal.Decimal: functools.partial(
        _read_text_unless_strict, TypeAdapter(decimal.Decimal)
    ),
    # A choice keeps its offset or lack of one. ``_datetime_validators`` adds the
    # conversion of a field that follows the UTC rule.
    _dt.datetime: functools.partial(_read_on_any_model, _parse_datetime),
    # A strict model also reads UUID text, because a store returns the text.
    UUID: functools.partial(
        _read_on_any_model, functools.partial(_read_text, TypeAdapter(UUID))
    ),
    bytes: functools.partial(_read_on_any_model, _decode_base64),
}


_SUB_SECOND_OFFSET = re.compile(r"([+-])00:00:00\.([0-9]{6})\Z")


def _read_isoformat(v: Any) -> Any:
    """Return the datetime whose ``isoformat()`` is the text ``v``, with its offset.

    Any other value is returned unchanged, so Pydantic checks it.
    """
    if not isinstance(v, str):
        return v
    try:
        parsed = _dt.datetime.fromisoformat(v)
    except ValueError:
        return v
    if parsed.isoformat() == v:
        return parsed
    # Some Python releases, such as 3.12.13, 3.13.12 and 3.14.3, read an offset
    # under one second as zero.
    match = _SUB_SECOND_OFFSET.search(v)
    if match is None:
        return v
    sign, digits = match.groups()
    offset = _dt.timedelta(microseconds=int(sign + digits))
    restored = parsed.replace(tzinfo=_dt.timezone(offset))
    # ``fromisoformat()`` also reads forms that ``isoformat()`` never writes,
    # such as a space separator with an offset under one second.
    return restored if restored.isoformat() == v else v


def _read_each(read: Callable[[Any], Any], v: Any) -> Any:
    """Apply ``read`` to each item of an iterable Pydantic accepts as a list.

    The items of a list come back as a list, those of any other collection as a
    tuple, and those of an iterable with no length, such as a generator, as a
    generator. Any other value is returned unchanged.
    """
    if not _is_list_input(v):
        return v
    # Pydantic walks the generator, so it stops at ``max_length``. It also wraps
    # an error that ``read`` raises there, so a collection is read here instead.
    if not isinstance(v, Collection):
        return (read(item) for item in v)
    items = [read(item) for item in v]
    # A strict model refuses any iterable but a list for a ``list`` field.
    return items if isinstance(v, list) else tuple(items)


def _read_set(read: Callable[[Any], Any], v: Any) -> Any:
    """Apply ``read`` to each item, as :func:`_read_each` does, and return a set for a set."""
    items = _read_each(read, v)
    # A strict model refuses a list for a ``set`` field.
    return set(items) if isinstance(v, set) else items


def _read_values(read: Callable[[Any], Any], v: Any) -> Any:
    """Apply ``read`` to each value of a mapping.

    The values of a ``dict`` come back in a ``dict``, and those of any other
    mapping in a read-only mapping. Any other value is returned unchanged.
    """
    if not isinstance(v, Mapping):
        return v
    values = {key: read(item) for key, item in v.items()}
    # A strict model refuses any mapping but a ``dict`` for a ``dict`` field.
    return values if isinstance(v, dict) else types.MappingProxyType(values)


def _alias_value(alias: TypeAliasType) -> Any:
    """Return the value of a ``type`` statement, or ``_UNRESOLVED`` when it does not evaluate."""
    try:
        return alias.__value__
    except Exception:  # noqa: BLE001 - the value is user code, such as a name declared later
        return _UNRESOLVED


def _type_statements_in(annotation: Any) -> list[TypeAliasType]:
    """Return the ``type`` statements written in ``annotation`` outside a ``NewType``, in the order written.

    A statement inside another statement's value, ``Annotated`` metadata and
    the content of a ``ClassVar`` are left out too.
    """
    if isinstance(annotation, TypeAliasType):
        return [annotation]
    args: list[Any] | tuple[Any, ...]
    if isinstance(annotation, list):
        # ``Callable[[A, B], C]`` keeps its parameter types in a list.
        args = annotation
    else:
        origin = get_origin(annotation)
        if origin is ClassVar:
            return []
        args = get_args(annotation)
        if origin is Annotated:
            args = args[:1]
        elif isinstance(origin, TypeAliasType):
            args = (origin, *args)
    return [alias for arg in args for alias in _type_statements_in(arg)]


def _holds_unresolved_alias(
    python_type: Any, seen: tuple[TypeAliasType, ...] = ()
) -> bool:
    """Return whether the type is or holds a ``type`` statement whose value does not evaluate."""
    if isinstance(python_type, TypeAliasType):
        if python_type in seen:
            return False
        value = _alias_value(python_type)
        return value is _UNRESOLVED or _holds_unresolved_alias(
            value, (*seen, python_type)
        )
    return any(_holds_unresolved_alias(arg, seen) for arg in get_args(python_type))


def _naive_time_reader(python_type: Any) -> Callable[[Any], Any] | None:
    """Return the reader that refuses an aware ``time``, or ``None`` for a type with no ``time``."""
    return _reader_through_aliases(python_type, _dt.time, read_naive_time)


def _timedelta_reader(python_type: Any) -> Callable[[Any], Any] | None:
    """Return the reader that refuses text with two readings, or ``None`` for a type with no ``timedelta``."""
    return _reader_through_aliases(
        python_type, _dt.timedelta, refuse_ambiguous_timedelta
    )


def _reader_through_aliases(
    python_type: Any,
    value_type: type,
    read: Callable[[Any], Any],
    seen: tuple[TypeAliasType, ...] = (),
) -> Callable[[Any], Any] | None:
    """Return ``read`` in the form that fits where ``python_type`` holds ``value_type``, or ``None`` when it holds none.

    The types are ``value_type``, and a ``list``, ``set`` or ``dict`` whose items
    or values are one of these types, each with or without ``| None``. A ``type``
    statement or ``Annotated[...]`` around one of them is unwrapped.
    """
    tp = _split_optional(python_type)[0]
    if isinstance(tp, TypeAliasType):
        # A type that refers to itself, as JSON does, has no end to unwrap.
        if tp in seen:
            return None
        value = _alias_value(tp)
        if value is _UNRESOLVED:
            return None
        return _reader_through_aliases(value, value_type, read, (*seen, tp))
    if get_origin(tp) is Annotated:
        return _reader_through_aliases(get_args(tp)[0], value_type, read, seen)
    if tp is value_type:
        return read
    return _container_reader(
        tp, lambda item: _reader_through_aliases(item, value_type, read, seen)
    )


def _reject_bool(v: Any) -> Any:
    if isinstance(v, bool):
        raise PydanticCustomError(
            "bool_not_number", "Input should be a valid number, not a boolean"
        )
    return v


def _reject_bool_each(v: Any, depth: int = 1) -> Any:
    """Apply :func:`_reject_bool` to each element of a list ``depth`` levels deep.

    Every iterable Pydantic accepts as a list is checked, including a set, a
    deque and a generator. A one-shot iterator is returned as a list holding
    the same elements, since checking it consumes it. A value that is not an
    iterable Pydantic accepts as a list is returned unchanged, so Pydantic
    reports it as it did before.
    """
    if not _is_list_input(v):
        return v
    # Walking a one-shot iterator consumes it, so Pydantic gets the list instead.
    items = list(v) if isinstance(v, Iterator) else v
    if depth == 1:
        for item in items:
            _reject_bool(item)
        return items
    originals = list(items)
    checked = [_reject_bool_each(item, depth - 1) for item in originals]
    # Keep the caller's value when no inner iterator had to be replaced.
    if items is v and all(
        new is old for new, old in zip(checked, originals, strict=True)
    ):
        return v
    return checked


def _untyped_dict_list_depth(spec: FieldSpec) -> int:
    """Return how many ``list[...]`` specs deep ``spec`` nests before a ``FieldSpec(dict | list)``.

    Returns 0 when the innermost ``content_type`` is any other type.
    """
    content = spec.content_type
    if get_origin(spec.python_type) is not list or not isinstance(content, FieldSpec):
        return 0
    if content.python_type == dict | list:
        return 1
    inner = _untyped_dict_list_depth(content)
    return inner + 1 if inner else 0


def _free_form_json_validator(annotation: Any) -> BeforeValidator | None:
    """Return the JSON content check for a free-form JSON annotation, or ``None``.

    The forms are ``dict[str, Any]``, ``list[Any]``, ``list[dict[str, Any]]``
    and ``dict[str, Any] | list[Any]``, in any spelling the legal-type check
    accepts, each with or without ``| None``.
    """
    tp = _split_optional(annotation)[0]
    if _is_json_dict(tp):
        return BeforeValidator(_require_json_content)
    if get_origin(tp) in (Union, types.UnionType) and _is_json_union(
        list(get_args(tp))
    ):
        return BeforeValidator(_require_json_content)
    if _is_json_list(tp):
        return BeforeValidator(functools.partial(_require_json_content_each, depth=1))
    return None


def _require_json_content_each(v: Any, depth: int = 1) -> Any:
    """Apply :func:`_require_json_content` to the items ``depth`` lists deep.

    Each of the ``depth`` outer levels may be any iterable Pydantic accepts as a
    list, such as a tuple or a generator, and is returned as a list. A value that
    is not such an iterable is returned unchanged, so Pydantic reports it.
    """
    return _require_json_content(_outer_lists(v, depth))


def _outer_lists(v: Any, depth: int) -> Any:
    if isinstance(v, (str, bytes, bytearray, Mapping)) or not isinstance(v, Iterable):
        return v
    if depth == 1:
        return list(v)
    return [_outer_lists(item, depth - 1) for item in v]


_JSON_SCALAR_TYPES = (type(None), bool, int, float, str)

# A path inside the content is a chain of ``(parent, step)`` pairs, with ``None``
# for the top level. The walk renders it only for an error, so a deep value does
# not hold a full path string at every level.
_JsonPath = tuple[Any, str] | None


def _require_json_content(v: Any) -> Any:
    """Return ``v`` unchanged when it holds only JSON content.

    JSON content is ``None``, a ``bool``, ``int``, finite ``float`` or ``str``, a
    ``list`` of JSON content, or a ``dict`` with ``str`` keys and JSON content
    values, at any depth. Each type must match exactly, so an enum member that
    subclasses ``int`` or ``str`` is refused. An ``int`` must have no more digits
    than ``sys.get_int_max_str_digits()`` allows, so ``json.dumps`` can write it.

    Raises:
        PydanticCustomError: A value or key inside ``v`` is of another type, a
            float is not finite, an int has too many digits, or a dict or list
            contains itself. The message names the type and its path inside ``v``.
    """
    # The walk keeps its own stack: Python's recursion limit would stop a
    # recursive walk on deeply nested content that JSON stores.
    ancestors: set[int] = set()
    stack: list[tuple[Any, _JsonPath, bool]] = [(v, None, False)]
    while stack:
        value, path, leaving = stack.pop()
        if leaving:
            ancestors.discard(id(value))
            continue
        children = _json_children(value, path)
        if not children:
            continue
        if id(value) in ancestors:
            raise PydanticCustomError(
                "json_value",
                "Value at {location} contains itself, which JSON cannot store",
                {"location": _json_location(path)},
            )
        ancestors.add(id(value))
        stack.append((value, path, True))
        # Reversed, so the walk visits items in the value's order. A dict's keys
        # are all checked in _json_children before any of its values.
        stack.extend(
            (child, child_path, False) for child, child_path in reversed(children)
        )
    return v


def _json_children(v: Any, path: _JsonPath) -> list[tuple[Any, _JsonPath]]:
    """Return the items of a JSON list or dict, each with its path.

    A JSON scalar has no items. Any other value raises ``PydanticCustomError``.
    """
    if type(v) in _JSON_SCALAR_TYPES:
        if type(v) is float and not math.isfinite(v):
            raise PydanticCustomError(
                "json_value",
                "Value at {location} is {value}, which is not a JSON number",
                {"location": _json_location(path), "value": repr(v)},
            )
        if type(v) is int:
            _require_writable_int(v, path)
        return []
    if is_list(v):
        return [(item, (path, f"[{index}]")) for index, item in enumerate(v)]
    if is_dict(v):
        return [(item, (path, _json_key_step(path, key))) for key, item in v.items()]
    raise PydanticCustomError(
        "json_value",
        "Value at {location} is of type {type}, which is not a JSON type",
        {
            "location": _json_location(path),
            "type": "set" if is_set(v) else type(v).__name__,
        },
    )


def _require_writable_int(v: int, path: _JsonPath) -> None:
    limit = sys.get_int_max_str_digits()
    # An int with more than ``limit`` digits has more than ``3 * limit`` bits, so
    # only such an int needs the conversion that finds its digit count.
    if not limit or v.bit_length() <= 3 * limit:
        return
    try:
        str(v)
    except ValueError:
        raise PydanticCustomError(
            "json_value",
            "Value at {location} is an int with more than {limit} digits, "
            "which json.dumps cannot write",
            {"location": _json_location(path), "limit": limit},
        ) from None


def _json_key_step(path: _JsonPath, key: Any) -> str:
    if type(key) is not str:
        raise PydanticCustomError(
            "json_value",
            "Key {key} at {location} is of type {type}, but a JSON key must be a str",
            {
                "key": reprlib.repr(key),
                "location": _json_location(path),
                "type": type(key).__name__,
            },
        )
    # A key that is not a plain name is quoted, so a key holding ``.`` or ``[``
    # and the empty key read unambiguously.
    if key.isidentifier():
        return f".{key}"
    return f"[{json.dumps(key)}]"


def _json_location(path: _JsonPath) -> str:
    if path is None:
        return "the top level"
    steps: list[str] = []
    while path is not None:
        path, step = path
        steps.append(step)
    return "'" + "".join(reversed(steps)).removeprefix(".") + "'"


def _coerce_to_str(v: Any) -> str:
    """Return ``v`` as a string, or ``None`` for ``None``.

    The descriptor field system accepted an ``int`` or a ``UUID`` for an identity.
    Pydantic's strict validation rejects both unless they are converted first.
    """
    if v is None:
        return v  # type: ignore[return-value]
    return str(v)


def _sanitize_string(v: str) -> str:
    if not isinstance(v, str):
        return v
    try:
        import bleach  # type: ignore[import-untyped]  # noqa: PLC0415

        cleaned: str = bleach.clean(v)
        return cleaned
    except ImportError:
        return v


def _domain_default_sanitize() -> bool:
    """Return the active domain's ``[field_defaults] sanitize`` setting.

    Returns ``False`` when there is no active domain, or when the
    ``field_defaults`` section or its ``sanitize`` key is missing.

    Raises:
        ConfigurationError: If the value is not a bool or a recognized
            true/false string.
    """
    # ``has_domain_context`` skips the "working outside of domain context" warning
    # that a ``current_domain`` check emits. A top-level import would cycle between
    # the domain and fields packages.
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    if not has_domain_context():
        return False
    try:
        raw = current_domain.config["field_defaults"]["sanitize"]
    except KeyError:
        # Only a missing key falls back. Config load rejects a malformed section. A
        # section changed in place after load raises below, so a typo never reads
        # as "do not sanitize".
        return False
    return _coerce_sanitize_flag(raw)


def _coerce_sanitize_flag(raw: Any) -> bool:
    """Return a ``field_defaults.sanitize`` config value as a bool.

    Environment variable interpolation yields only strings. With the variable
    unset, ``"${SANITIZE|false}"`` gives ``"false"``, which ``bool()`` reads as
    true. A string is matched, ignoring case, against the
    spellings the config validator accepts.

    Raises:
        ConfigurationError: The value is neither a bool nor a known spelling. Config
            load rejects such a value, so it reaches here only from a config changed
            in place after load.
    """
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in TRUTHY_FLAG_SPELLINGS:
            return True
        if text in FALSY_FLAG_SPELLINGS:
            return False
    raise ConfigurationError(
        f"`field_defaults.sanitize` must be a boolean, got {raw!r}",
        code=DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS,
        location="Config2 ([field_defaults] sanitize)",
    )


@dataclass(frozen=True)
class _Sanitizer:
    """A validator that sanitizes a string and checks its length bounds.

    The validator returns the sanitized value. Escaping makes a string longer.
    Stripping comments and attributes makes it shorter. The validator checks
    ``min_length`` and ``max_length`` again against the sanitized value, so a
    value accepted on write survives serialization and replay. See ADR-0026.

    Args:
        min_length: The shortest sanitized string the field accepts. ``None``
            sets no minimum.
        max_length: The longest sanitized string the field accepts. ``None`` sets
            no maximum.
        always: ``True`` for an explicit ``sanitize=True``: always sanitize.
            ``False`` for an unset ``sanitize`` option: sanitize only when the
            active domain sets ``[field_defaults] sanitize = true``, and
            otherwise return the value unchanged with no length check.
    """

    min_length: int | None
    max_length: int | None
    always: bool

    def __call__(self, v: Any) -> Any:
        """Return the sanitized value.

        Raises:
            PydanticCustomError: The sanitized string is outside the length bounds.
        """
        # No domain has registered the field when it is built. The validator reads
        # the domain setting on each call instead.
        if not self.always and not _domain_default_sanitize():
            return v
        cleaned = _sanitize_string(v)
        if isinstance(cleaned, str):
            length = len(cleaned)
            # Pydantic's own length error types, so a field's ``max_length``
            # or ``min_length`` text covers this check too.
            if self.max_length is not None and length > self.max_length:
                raise PydanticCustomError(
                    "string_too_long",
                    f"String has {length} characters after sanitization, "
                    f"exceeding max_length of {self.max_length}",
                )
            if self.min_length is not None and length < self.min_length:
                raise PydanticCustomError(
                    "string_too_short",
                    f"String has {length} characters after sanitization, "
                    f"below min_length of {self.min_length}",
                    {"min_length": self.min_length},
                )
        return cleaned
