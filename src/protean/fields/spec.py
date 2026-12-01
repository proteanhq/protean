"""FieldSpec: the domain-native field declaration carrier.

A FieldSpec is a plain data object that carries type information and constraints.
It is consumed during class creation and translated into Pydantic-compatible
``Annotated[type, Field(...)]`` annotations.  After the metaclass runs, only
Pydantic's native machinery remains; FieldSpec itself is not stored on the class.
"""

import contextlib
import datetime as _dt
import decimal
import functools
import inspect
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping
from enum import Enum
from typing import Annotated, Any, Literal, final, get_args, get_origin
from uuid import uuid4

from pydantic import AfterValidator, BeforeValidator
from pydantic import Field as PydanticField
from pydantic_core import PydanticCustomError
from typing_extensions import override

from protean.exceptions import ConfigurationError
from protean.exceptions import ValidationError as ProteanValidationError
from protean.fields.base import (
    EMPTY_VALUES,
    _FieldValidatorError,
    normalize_field_renamed_from,
)
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    FALSY_FLAG_SPELLINGS,
    TRUTHY_FLAG_SPELLINGS,
    _generate_identity,
    _normalize_deprecated,
    _stdlib_timezone,
    _stdlib_timezone_each,
)
from protean.utils.globals import current_domain


# ---------------------------------------------------------------------------
# Sentinel for "no default provided"
# ---------------------------------------------------------------------------
@final
class _UNSET_TYPE:
    """Sentinel indicating no default was provided."""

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


# ---------------------------------------------------------------------------
# FieldSpec
# ---------------------------------------------------------------------------
class FieldSpec:
    """Domain-native field declaration carrier.

    A FieldSpec records the user's intent (``String(max_length=50)``) and
    translates it into a Pydantic ``Annotated[type, Field(...)]`` during
    class creation.  It is **not** a descriptor (it has no ``__get__`` or
    ``__set__``) and is discarded after the class is built.
    """

    # Auto()-specific metadata, set on the instance by the ``Auto`` factory
    # (see ``protean.fields.simple``) and read back here via ``getattr`` with
    # a default.  Declared for static checkers; not initialized in ``__init__``.
    _increment: bool
    _identity_strategy: str | None
    _identity_function: Callable[..., Any] | str | None
    _identity_type: str | None
    # Set by the ``List`` factory when the deprecated ``pickled=`` argument is
    # passed, so ``protean check`` can surface the usage. Read via ``getattr``
    # with a ``False`` default; absent on every other spec.
    _pickled_deprecated: bool
    # The custom type's Pydantic validators and serializers, set by the
    # ``Custom`` factory. ``resolve_type`` attaches them to the annotation;
    # keeping them off ``python_type`` leaves the base type visible to the
    # type-specific constraint resolution. Read via ``getattr`` with an empty
    # default; absent on every other spec.
    _custom_metadata: tuple[Any, ...]

    def __init__(
        self,
        python_type: type,
        *,
        # Field kind marker (for adapter-layer discrimination)
        field_kind: str = "standard",  # "standard", "text", "identifier", "auto"
        # Common arguments
        required: bool = False,
        default: Any = _UNSET,
        identifier: bool = False,
        unique: bool = False,
        choices: type[Enum]
        | list[Any]
        | tuple[Any, ...]
        | None = None,  # supports Enum classes too
        description: str = "",
        referenced_as: str | None = None,
        # Type-specific constraints
        max_length: int | None = None,
        min_length: int | None = None,
        max_value: float | decimal.Decimal | None = None,
        min_value: float | decimal.Decimal | None = None,
        # Decimal-specific, mapped to NUMERIC with this precision and scale
        precision: int | None = None,
        scale: int | None = None,
        # Container-specific
        content_type: Any = None,  # For List fields
        # Sanitization — tri-state for String/Text: True (always clean),
        # False (never), None (unset → consult the domain-level
        # ``[field_defaults] sanitize`` default, which itself defaults to
        # False). Other field kinds never expose this and stay unset.
        sanitize: bool | None = None,  # For String/Text — runs bleach.clean()
        # Lifecycle timestamps (DateTime/Date only) — Django-parity flags that
        # let the persistence layer stamp the field on save.
        auto_now_add: bool = False,  # set to now() on the CREATE save
        auto_now: bool = False,  # set to now() on every save (create + update)
        # Validators
        validators: Iterable[Callable[..., Any]] = (),  # Per-field validator callables
        # Error messages
        error_messages: dict[str, str] | None = None,
        # Status transitions
        transitions: dict[Any, Any]
        | None = None,  # For Status fields — {state: [allowed_targets]}
        # Deprecation metadata
        deprecated: str | dict[str, Any] | None = None,
        # Old field name(s) this field was renamed from
        renamed_from: str | list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.python_type = python_type
        self.field_kind = field_kind
        self.required = required
        self.default = default
        self.identifier = identifier
        self.unique = unique
        self.choices = choices
        self.description = description
        self.referenced_as = referenced_as
        self.max_length = max_length
        self.min_length = min_length
        self.max_value = max_value
        self.min_value = min_value
        self.precision = precision
        self.scale = scale
        self.content_type = content_type
        self.sanitize = sanitize
        self.auto_now_add = auto_now_add
        self.auto_now = auto_now
        self.validators = list(validators)
        self.error_messages = error_messages
        self.transitions = (
            self._normalize_transitions(transitions) if transitions else None
        )
        self._auto_generated = False
        self.deprecated = _normalize_deprecated(deprecated)
        self.renamed_from = normalize_field_renamed_from(renamed_from)

        # Warn if required=True with an explicit default
        if self.required and self.default is not _UNSET:
            warnings.warn(
                "Field declared with required=True and an explicit default. "
                "The default will be honored; the field is effectively not required.",
                stacklevel=3,
            )

        # auto_now / auto_now_add are Django-parity, save-time stamps and only
        # apply to temporal fields. They are mutually exclusive.
        if self.auto_now or self.auto_now_add:
            if self.python_type not in (_dt.datetime, _dt.date):
                raise ProteanValidationError(
                    {
                        "auto_now": [
                            (
                                "auto_now/auto_now_add are only supported on "
                                "DateTime and Date fields"
                            )
                        ]
                    }
                )
            if self.auto_now and self.auto_now_add:
                raise ProteanValidationError(
                    {
                        "auto_now": [
                            (
                                "auto_now and auto_now_add are mutually exclusive: "
                                "auto_now stamps on every save, auto_now_add only on "
                                "create"
                            )
                        ]
                    }
                )
            if self.required:
                raise ProteanValidationError(
                    {
                        "auto_now": [
                            (
                                "auto_now/auto_now_add fields cannot be required: the "
                                "value is stamped at save time, so the field must be "
                                "optional (drop required=True)"
                            )
                        ]
                    }
                )

    # ------------------------------------------------------------------
    # Resolution methods
    # ------------------------------------------------------------------
    def resolve_type(self) -> Any:
        """Return the Python type annotation for Pydantic.

        Handles choices → Literal, and optional wrapping.
        """
        resolved: Any = self.python_type

        # If choices is set, replace with Literal
        if self.choices is not None:
            if isinstance(self.choices, type) and issubclass(self.choices, Enum):
                choices_values = tuple(item.value for item in self.choices)
            else:
                choices_values = tuple(self.choices)
            resolved = Literal[choices_values]

        # A custom field carries its type's validators and serializers on the
        # spec; attach them here so Pydantic gets a type it can parse.
        custom_metadata = getattr(self, "_custom_metadata", ())
        if custom_metadata:
            resolved = Annotated[(resolved, *custom_metadata)]

        # Wrap in Optional when not required, no explicit default, and not identifier.
        # Auto-increment identifiers are also Optional since the DAO assigns
        # the actual integer value at persistence time.
        is_increment_id = self.identifier and getattr(self, "_increment", False)
        if (
            not self.required
            and self.default is _UNSET
            and (not self.identifier or is_increment_id)
        ):
            resolved = resolved | None

        return resolved

    def resolve_field_kwargs(self) -> dict[str, Any]:
        """Return the kwargs dict for ``pydantic.Field(...)``."""
        kwargs: dict[str, Any] = {}
        json_extra: dict[str, Any] = {}

        _add_length_and_value_bounds(self, kwargs)
        _add_decimal_precision(self, kwargs, json_extra)
        _add_identifier_default(self, kwargs, json_extra)
        _add_default(self, kwargs)

        # Description
        if self.description:
            kwargs["description"] = self.description

        _add_protean_metadata(self, json_extra)

        if json_extra:
            kwargs["json_schema_extra"] = json_extra

        return kwargs

    def resolve_annotated(self) -> Any:
        """Combine resolved type and field kwargs into ``Annotated[type, Field(...)]``.

        Per-field ``validators`` are appended as ``AfterValidator`` wrappers on
        the ``Annotated`` metadata. A sanitization ``AfterValidator`` is appended
        for an explicit ``sanitize=True`` *and* for a String/Text field that
        leaves ``sanitize`` unset: the unset field cannot decide at build time
        whether it sanitizes, because that depends on the domain-level
        ``[field_defaults] sanitize`` default, which is only known at validation
        time. So the unset field carries the validator and the validator returns
        the value untouched when the domain default is off. Only an explicit
        ``sanitize=False`` gets no validator at all.
        """
        resolved_type = self.resolve_type()
        field_kwargs = self.resolve_field_kwargs()
        pydantic_field = PydanticField(**field_kwargs)

        extra_validators: list[Any] = _type_coercion_validators(self)

        sanitize_validator = _sanitize_after_validator(self)
        if sanitize_validator is not None:
            extra_validators.append(sanitize_validator)

        # Per-field validators via AfterValidator
        if self.validators:
            extra_validators.append(
                AfterValidator(_make_protean_validators_runner(list(self.validators)))
            )

        if extra_validators:
            return Annotated[
                resolved_type,
                pydantic_field,
                *extra_validators,
            ]
        return Annotated[resolved_type, pydantic_field]

    @staticmethod
    def _normalize_transitions(
        transitions: dict[Any, Any],
    ) -> dict[str, list[str]]:
        """Normalize Enum members in a transition map to string values.

        Accepts both Enum members and raw strings as keys/values::

            {OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED]}
            # becomes
            {"DRAFT": ["PLACED", "CANCELLED"]}
        """
        normalized: dict[str, list[str]] = {}
        for source, targets in transitions.items():
            key = source.value if isinstance(source, Enum) else str(source)
            normalized[key] = [
                t.value if isinstance(t, Enum) else str(t) for t in targets
            ]
        return normalized

    @override
    def __repr__(self) -> str:
        factory_name = _factory_name(self)
        parts = _repr_declared_parts(self) + _repr_factory_parts(self, factory_name)
        return f"{factory_name}({', '.join(parts)})"


# ---------------------------------------------------------------------------
# FieldSpec helpers
#
# Module-level functions, so no new private name lands on FieldSpec where a
# subclass could override it.
# ---------------------------------------------------------------------------
def _add_length_and_value_bounds(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    # String-type constraints (only for str-based types)
    if isinstance(spec.python_type, type) and issubclass(spec.python_type, str):
        if spec.max_length is not None:
            kwargs["max_length"] = spec.max_length
        if spec.min_length is not None:
            kwargs["min_length"] = spec.min_length
        # required=True on string fields means non-empty
        if spec.required and spec.min_length is None:
            kwargs["min_length"] = 1

    # Numeric constraints
    if spec.max_value is not None:
        kwargs["le"] = spec.max_value
    if spec.min_value is not None:
        kwargs["ge"] = spec.min_value


def _add_decimal_precision(
    spec: FieldSpec, kwargs: dict[str, Any], json_extra: dict[str, Any]
) -> None:
    # Decimal precision/scale → Pydantic validation + adapter metadata
    # (read back by ResolvedField for the SQLAlchemy NUMERIC(p, s) mapping).
    if spec.python_type is not decimal.Decimal:
        return
    if spec.precision is not None:
        kwargs["max_digits"] = spec.precision
        json_extra["precision"] = spec.precision
    if spec.scale is not None:
        kwargs["decimal_places"] = spec.scale
        json_extra["scale"] = spec.scale


def _add_identifier_default(
    spec: FieldSpec, kwargs: dict[str, Any], json_extra: dict[str, Any]
) -> None:
    if not spec.identifier:
        return
    json_extra["identifier"] = True
    if spec.default is not _UNSET:
        return
    if getattr(spec, "_increment", False):
        # Auto-increment identifiers: the DAO handles the
        # actual value generation; default to None here.
        kwargs["default"] = None
    elif spec.field_kind in ("identifier", "auto"):
        # Use _generate_identity with identity_* options from Auto()
        _id_strategy = getattr(spec, "_identity_strategy", None)
        _id_function = getattr(spec, "_identity_function", None)
        _id_type = getattr(spec, "_identity_type", None)

        kwargs["default_factory"] = lambda s=_id_strategy, f=_id_function, t=_id_type: (
            _generate_identity(
                identity_strategy=s,
                identity_function=f,
                identity_type=t,
            )
        )
        # Ensure the default_factory result is validated so
        # that BeforeValidator(_coerce_to_str) can coerce
        # UUID objects to str for identity fields.
        kwargs["validate_default"] = True


def _add_default(spec: FieldSpec, kwargs: dict[str, Any]) -> None:
    # For non-identifier Auto fields, auto-generate UUIDs unless increment
    if (
        not spec.identifier
        and spec.field_kind == "auto"
        and spec.default is _UNSET
        and not getattr(spec, "_increment", False)
    ):
        kwargs["default_factory"] = lambda: str(uuid4())

    # Handle default
    if spec.default is not _UNSET:
        if callable(spec.default):
            kwargs["default_factory"] = spec.default
        elif isinstance(spec.default, (list, dict)):
            # Prevent mutable default bug
            kwargs["default_factory"] = lambda d=spec.default: type(d)(d)
        else:
            kwargs["default"] = spec.default
    elif not spec.required and not spec.identifier and "default_factory" not in kwargs:
        kwargs["default"] = None


def _add_protean_metadata(spec: FieldSpec, json_extra: dict[str, Any]) -> None:
    # Collect Protean-only metadata into json_schema_extra
    if spec.unique:
        json_extra["unique"] = True
    if spec.referenced_as:
        json_extra["referenced_as"] = spec.referenced_as
    if spec.field_kind != "standard":
        json_extra["field_kind"] = spec.field_kind
    # Only an explicit ``sanitize=True`` is recorded in the IR: it is the
    # declared intent. An unset field (the new default) carries no marker,
    # because whether it sanitizes depends on the domain default resolved at
    # validation time, not on anything the field declares.
    if spec.sanitize is True:
        json_extra["sanitize"] = True
    if spec.auto_now:
        json_extra["auto_now"] = True
    if spec.auto_now_add:
        json_extra["auto_now_add"] = True
    if getattr(spec, "_increment", False):
        json_extra["increment"] = True
    if spec.validators:
        json_extra["_validators"] = list(spec.validators)
    if spec.error_messages:
        json_extra["_error_messages"] = spec.error_messages
    if spec._auto_generated:
        json_extra["_auto_generated"] = True
    if spec.transitions is not None:
        json_extra["transitions"] = spec.transitions
    if spec.deprecated is not None:
        json_extra["_deprecated"] = spec.deprecated
    if spec.renamed_from is not None:
        json_extra["_renamed_from"] = spec.renamed_from


def _type_coercion_validators(spec: FieldSpec) -> list[Any]:
    validators: list[Any] = []

    # Coerce non-str values (e.g. int, UUID) to str for identifier
    # and auto fields.  The old field system did this automatically;
    # Pydantic v2 strict mode rejects them otherwise.
    # Applies when:
    #   - The field is marked as identifier=True, OR
    #   - The field_kind is "identifier" or "auto" (e.g. Identifier()
    #     used as a reference, not just as the entity's identity)
    # Excludes Auto(increment=True) fields that store integer sequences.
    if spec.python_type is str and (
        spec.identifier or spec.field_kind in ("identifier", "auto")
    ):
        validators.append(BeforeValidator(_coerce_to_str))

    if spec.python_type is _dt.datetime:
        validators.append(AfterValidator(_stdlib_timezone))
    elif _is_datetime_list(spec.python_type):
        # On the list itself, not its element type: adapters and the IR
        # read the element type and expect a plain ``datetime``.
        validators.append(AfterValidator(_stdlib_timezone_each))

    # Before, not after: Pydantic's lax mode has already turned a bool into
    # ``1`` or ``1.0`` by the time an after-validator sees it.
    if spec.python_type is int or spec.python_type is float:
        validators.append(BeforeValidator(_reject_bool))
    elif depth := _numeric_list_depth(spec.python_type):
        # On the list itself, for the same reason as the datetime list above.
        validators.append(
            BeforeValidator(functools.partial(_reject_bool_each, depth=depth))
        )

    return validators


def _sanitize_after_validator(spec: FieldSpec) -> AfterValidator | None:
    # Sanitization via AfterValidator. The field's length bounds are
    # re-enforced on the sanitized (stored) value so a value that passes on
    # write always round-trips through serialization and replay — bleach can
    # otherwise store a value out of bounds (escaping grows it, comment /
    # attribute stripping shrinks it). ``choices`` fields are never sanitized:
    # the value must match a declared choice exactly, and HTML-escaping a
    # closed vocabulary would break that match. See ADR-0026.
    #
    # The framework default is now ``sanitize=False``: a String/Text
    # field left unset does not sanitize unless a domain turns it on via
    # ``[field_defaults] sanitize = true``. So the validator is attached
    # whenever ``sanitize`` is not explicitly False (explicit True, or unset
    # on a String/Text field), and it decides at call time whether to clean:
    #   - explicit True  → always cleans (``always=True``)
    #   - unset (None)   → cleans only when the active domain's field default
    #                      is True (``always=False``); with no active domain
    #                      it falls back to the framework default and does not
    #                      clean.
    # Explicit False attaches no validator, so a raw field keeps its
    # raw-input length behavior and pays no per-value cost.
    sanitize_applies = spec.sanitize is True or (
        spec.sanitize is None and spec.field_kind in ("standard", "text")
    )
    if not (
        sanitize_applies
        and spec.choices is None
        and isinstance(spec.python_type, type)
        and issubclass(spec.python_type, str)
    ):
        return None

    # Mirror the effective ``min_length`` from ``_add_length_and_value_bounds``:
    # a required string has an implicit lower bound of 1.
    effective_min_length = spec.min_length
    if effective_min_length is None and spec.required:
        effective_min_length = 1
    return AfterValidator(
        _make_sanitize_validator(
            effective_min_length,
            spec.max_length,
            always=spec.sanitize is True,
        )
    )


def _make_protean_validators_runner(
    validators: list[Callable[..., Any]],
) -> Callable[[Any], Any]:
    def _run_protean_validators(v: Any) -> Any:
        # Skip validators for empty values, matching the legacy field
        # system and the documented order (empty -> choices -> cast ->
        # validators). An optional field left unset arrives here as None
        # and must not be validated.
        if v in EMPTY_VALUES:
            return v
        for validator_fn in validators:
            try:
                validator_fn(v)
            except ProteanValidationError as e:
                # Re-raise as a ValueError so Pydantic catches it and maps
                # it to the field name, which the converter needs to key
                # the messages. If the validator set an error string on
                # itself, that string replaces the messages.
                messages = getattr(validator_fn, "error", e.messages)
                raise _FieldValidatorError(messages, e.codes) from e
        return v

    return _run_protean_validators


# Map (python_type, field_kind) to user-friendly factory name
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
    # For container types (list[X], dict), extract the origin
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
    if spec.referenced_as:
        parts.append(f"referenced_as={spec.referenced_as!r}")
    if spec.default is not _UNSET:
        if callable(spec.default):
            parts.append(f"default={spec.default.__name__}")
        else:
            parts.append(f"default={spec.default!r}")
    if spec.max_length is not None:
        parts.append(f"max_length={spec.max_length}")
    if spec.min_length is not None:
        parts.append(f"min_length={spec.min_length}")
    if spec.max_value is not None:
        parts.append(f"max_value={spec.max_value}")
    if spec.min_value is not None:
        parts.append(f"min_value={spec.min_value}")
    return parts


def _repr_factory_parts(spec: FieldSpec, factory_name: str) -> list[str]:
    parts: list[str] = []
    # Show sanitize only when it deviates from the factory default, which is
    # now unset (``None``). Both explicit values deviate, and they are no
    # longer interchangeable: under ``[field_defaults] sanitize = true`` an
    # unset field cleans while an explicit ``sanitize=False`` stays raw, so
    # hiding the False would make a per-field opt-out invisible.
    if factory_name in ("String", "Text") and spec.sanitize is not None:
        parts.append(f"sanitize={spec.sanitize}")
    # Show increment for Auto fields
    if factory_name == "Auto" and getattr(spec, "_increment", False):
        parts.append("increment=True")
    # Show transition count for Status fields
    if factory_name == "Status" and spec.transitions:
        n_rules = sum(len(v) for v in spec.transitions.values())
        parts.append(f"transitions=<{n_rules} rules>")
    return parts


# ---------------------------------------------------------------------------
# Class creation helper — shared by all base classes
# ---------------------------------------------------------------------------
def resolve_fieldspecs(cls: type) -> None:
    """Transform FieldSpec declarations into Pydantic-compatible annotations.

    Called from ``__init_subclass__`` in each domain element base class
    (BaseEntity, BaseValueObject, BaseMessageType, BaseProjection).

    Handles two declaration styles:
    - Assignment: ``name = String(max_length=50)``  → FieldSpec in ``vars(cls)``
    - Annotation: ``name: String(max_length=50)``   → FieldSpec in ``cls.__annotations__``
    """
    own_annots = inspect.get_annotations(cls)
    resolved_annots = dict(own_annots)

    # Track original FieldSpecs for downstream metadata access
    field_meta: dict[str, FieldSpec] = {}

    # 1. Scan class namespace for assignment-style FieldSpecs
    names_to_remove: list[str] = []
    for name, value in list(vars(cls).items()):
        if isinstance(value, FieldSpec):
            resolved_annots[name] = value.resolve_annotated()
            field_meta[name] = value
            names_to_remove.append(name)

    # Remove FieldSpec objects from namespace so Pydantic doesn't see them
    for name in names_to_remove:
        with contextlib.suppress(AttributeError):
            delattr(cls, name)

    # 2. Scan annotations for annotation-style FieldSpecs
    for name, annot_value in list(own_annots.items()):
        if isinstance(annot_value, FieldSpec):
            if name in field_meta:
                # Assignment took precedence; skip annotation duplicate
                warnings.warn(
                    f"Field '{name}' declared in both assignment and annotation "
                    f"style. Using assignment style.",
                    stacklevel=2,
                )
                continue
            resolved_annots[name] = annot_value.resolve_annotated()
            field_meta[name] = annot_value

    cls.__annotations__ = resolved_annots

    # Store FieldSpec metadata for downstream access (adapters, reflection)
    if field_meta:
        existing: dict[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
        setattr(cls, "__protean_field_meta__", {**existing, **field_meta})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _is_datetime_list(tp: Any) -> bool:
    """Whether ``tp`` is a list of datetimes, at any depth of nesting."""
    args = get_args(tp)
    if get_origin(tp) is not list or len(args) != 1:
        return False
    return args[0] is _dt.datetime or _is_datetime_list(args[0])


def _numeric_list_depth(tp: Any) -> int:
    """How many lists deep ``tp`` nests before an ``int`` or ``float`` element.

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
    """Whether ``tp`` is a ``Literal`` whose values are all ``int`` or ``float``."""
    values = get_args(tp)
    return (
        get_origin(tp) is Literal
        and bool(values)
        and all(type(value) in (int, float) for value in values)
    )


def _reject_bool(v: Any) -> Any:
    """Raise a Pydantic validation error for ``True`` or ``False``.

    Any other value is returned unchanged.
    """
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
    if isinstance(v, (str, bytes, bytearray, Mapping)) or not isinstance(v, Iterable):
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


def _coerce_to_str(v: Any) -> str:
    """Coerce a value to ``str`` for identifier/auto fields.

    The old Protean field system automatically coerced ``int``, ``UUID``,
    etc. to ``str``.  This ``BeforeValidator`` restores that behavior
    under Pydantic v2's strict validation.
    """
    if v is None:
        return v  # type: ignore[return-value]
    return str(v)


def _sanitize_string(v: str) -> str:
    """Sanitise a string value using bleach (if available)."""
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
    # ``has_domain_context`` reads the context stack without emitting the
    # "working outside of domain context" warning that a bare ``current_domain``
    # truthiness check would. Imported locally to avoid a domain <-> fields
    # import cycle, matching the other call sites in the codebase.
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    if not has_domain_context():
        return False
    try:
        raw = current_domain.config["field_defaults"]["sanitize"]
    except KeyError:
        # Only a missing key falls back. A malformed section is rejected at
        # config load; one mutated in place after load raises here, so a typo
        # cannot read as "do not sanitize" on a security-relevant setting.
        return False
    return _coerce_sanitize_flag(raw)


def _coerce_sanitize_flag(raw: Any) -> bool:
    """Read a ``field_defaults.sanitize`` config value as a bool.

    A real bool passes straight through. Config env-var interpolation only ever
    yields strings, so ``[field_defaults] sanitize = "${SANITIZE|false}"`` with
    the var unset resolves to the string ``"false"``; a plain ``bool(...)`` on
    that reads True and would silently sanitize, the opposite of what the
    operator wrote. Parse the recognized string spellings instead
    (case-insensitive), which are the same set the config validator accepts.

    Anything else is malformed. ``Config2._validate_field_defaults`` rejects it
    at load, so it only reaches here from a config mutated in place after load;
    raise rather than read it as "do not sanitize".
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


def _make_sanitize_validator(
    min_length: int | None, max_length: int | None, always: bool
) -> Callable[[Any], Any]:
    """Build a validator that sanitizes a string and checks its length bounds.

    The validator returns the sanitized value. Sanitizing can make a string
    longer or shorter, so the validator checks ``min_length`` and
    ``max_length`` again against the sanitized value. See ADR-0026.

    Args:
        min_length: The field's minimum length, or ``None``.
        max_length: The field's maximum length, or ``None``.
        always: ``True`` for an explicit ``sanitize=True``: always sanitize.
            ``False`` for an unset ``sanitize`` option: sanitize only when the
            active domain sets ``[field_defaults] sanitize = true``, and
            otherwise return the value unchanged with no length check.

    Returns:
        The validator. It raises ``ValueError`` when the sanitized string is
        outside the length bounds.
    """

    def _sanitize(v: Any) -> Any:
        # The domain default is read per call: the field is built before it is
        # registered with any domain, so the default is not known earlier.
        if not always and not _domain_default_sanitize():
            return v
        cleaned = _sanitize_string(v)
        if isinstance(cleaned, str):
            length = len(cleaned)
            if max_length is not None and length > max_length:
                raise ValueError(
                    f"String has {length} characters after sanitization, "
                    f"exceeding max_length of {max_length}"
                )
            if min_length is not None and length < min_length:
                raise ValueError(
                    f"String has {length} characters after sanitization, "
                    f"below min_length of {min_length}"
                )
        return cleaned

    return _sanitize
