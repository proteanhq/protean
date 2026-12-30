"""The value object base class, its factory, and the projection of an entity into a value object."""

import contextlib
import copy
import inspect
import logging
from collections import defaultdict
from collections.abc import Callable, Mapping
from functools import reduce
from operator import or_
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    ForwardRef,
    Self,
    Union,
    cast,
    get_args,
    get_origin,
    override,
)

from pydantic import BaseModel, BeforeValidator, ConfigDict
from pydantic import Field as PydanticField
from pydantic import ValidationError as PydanticValidationError
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from protean.exceptions import (
    IncorrectUsageError,
    NotSupportedError,
    ValidationError,
)
from protean.fields.association import HasMany, HasOne, Reference
from protean.fields.basic import ValueObjectList
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    ComputedField,
    check_computed_methods,
    computed_fields,
    find_computed_value_object,
    refuse_computed_assignment,
    refuse_computed_values,
)
from protean.fields.conversion import Conversion
from protean.fields.embedded import ValueObject as ValueObjectDescriptor
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.embedded import _DescriptorRefusesDict
from protean.fields.legal_types import refuse_association_field
from protean.fields.naive_time import naive_time_validator
from protean.fields.resolved import (
    ResolvedField,
    custom_field_declaration,
    validation_error_from_pydantic,
)
from protean.fields.spec import (
    FieldSpec,
    _base64_reader,
    _FieldDeclaration,
    _isoformat_reader,
    _item_floor,
    _late_time_check,
    _LateTimeCheck,
    _literal_reader,
    _status_items_refuse_text,
    adopt_mixin_declarations,
    check_annotations_beside,
    fill_time_roles,
    is_rebuilding,
    is_rebuilding_instance,
    rebuilding,
    refuse_field_call_on_descriptor,
    refuse_init_false,
    refuse_reserved_field_name,
    refuse_save_time_role,
    resolve_fieldspecs,
    time_role_fields,
)
from protean.fields.tracked import freeze_fields
from protean.fields.utc_datetime import utc_validators
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
    _refuse_positional,
    _register_invariants,
)
from protean.utils.class_form import (
    COPIED_FROM,
    FRAMEWORK_BUILT,
    check_held,
)
from protean.utils.container import Element, OptionsMixin
from protean.utils.element_metaclass import ElementModelMetaclass
from protean.utils.from_dict import build_from_dict
from protean.utils.reflection import (
    _FIELDS,
    _field_value,
    _stored_field_names,
)
from protean.utils.reflection import fields as get_fields

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# Core schema leaf types whose ``hash`` agrees with ``==`` for every value,
# across types too (``hash(1) == hash(Decimal("1.0"))``). Pydantic casts a
# subclass of ``int``, ``float``, ``Decimal`` or ``str``, such as an ``IntEnum``
# member, to the base type. It keeps a subclass instance of the other types,
# and that subclass can be unhashable. ``__hash__`` then raises a
# ``TypeError`` that names the field.
_VALUE_HASHED_SCHEMA_TYPES: frozenset[str] = frozenset(
    {
        "none",
        "bool",
        "int",
        "float",
        "decimal",
        "str",
        "bytes",
        "date",
        "datetime",
        "time",
        "timedelta",
        "uuid",
    }
)

_VALUE_HASHED_LITERAL_TYPES: frozenset[type] = frozenset(
    {type(None), str, bytes, bool, int, float}
)

# Modules whose after-validators return a value of the type they were given.
# These validators sanitize, normalize time zones, and run the field's own
# validators. A user's ``AfterValidator`` can return any type.
_TYPE_PRESERVING_VALIDATOR_MODULES: frozenset[str] = frozenset(
    {"protean.fields.spec", "protean.utils"}
)


def _schema_hashes_by_value(
    schema: Mapping[str, Any],
    definitions: Mapping[str, Mapping[str, Any]],
    resolving: frozenset[str] = frozenset(),
) -> bool:
    """Return whether every value the core ``schema`` produces hashes in agreement with ``==``.

    Equal values that one field accepts can differ in hashability. Hashing
    whatever value arrives would then give equal value objects different
    hashes.
    A schema type not named here does not bound its output and returns
    ``False``. These types include containers, ``any``, enums, plain and wrap
    validators, custom types, and the ``lax-or-strict`` and ``json-or-python``
    pairs that Pydantic builds around instance checks.
    """
    kind = schema["type"]
    if kind in _VALUE_HASHED_SCHEMA_TYPES:
        return True
    if kind in ("nullable", "default", "function-before", "function-after"):
        return _wrapper_schema_hashes_by_value(schema, definitions, resolving)
    if kind in ("union", "tagged-union"):
        return _union_schema_hashes_by_value(schema, definitions, resolving)
    if kind == "literal":
        return all(
            type(value) in _VALUE_HASHED_LITERAL_TYPES for value in schema["expected"]
        )
    if kind == "model":
        # A nested value object's hash agrees with its own ``==``.
        return issubclass(schema["cls"], BaseValueObject)
    if kind == "definition-ref":
        ref = schema["schema_ref"]
        if ref in resolving or ref not in definitions:
            return False
        return _schema_hashes_by_value(definitions[ref], definitions, resolving | {ref})
    return False


def _wrapper_schema_hashes_by_value(
    schema: Mapping[str, Any],
    definitions: Mapping[str, Mapping[str, Any]],
    resolving: frozenset[str],
) -> bool:
    if schema["type"] == "function-after":
        function = schema["function"]["function"]
        if (
            getattr(function, "__module__", None)
            not in _TYPE_PRESERVING_VALIDATOR_MODULES
        ):
            return False
    return _schema_hashes_by_value(schema["schema"], definitions, resolving)


def _union_schema_hashes_by_value(
    schema: Mapping[str, Any],
    definitions: Mapping[str, Mapping[str, Any]],
    resolving: frozenset[str],
) -> bool:
    if schema["type"] == "tagged-union":
        choices = list(schema["choices"].values())
    else:
        choices = [
            choice[0] if isinstance(choice, tuple) else choice
            for choice in schema["choices"]
        ]
    return all(
        _schema_hashes_by_value(choice, definitions, resolving) for choice in choices
    )


def _value_hashed_field_names(model_schema: Mapping[str, Any]) -> frozenset[str]:
    """Return the names of the fields in a model's core schema that hash by value."""
    definitions: dict[str, Mapping[str, Any]] = {}
    node = model_schema
    # Model validators and shared definitions wrap the ``model-fields`` node.
    while node["type"] != "model-fields":
        if node["type"] == "definitions":
            definitions.update((d["ref"], d) for d in node["definitions"])
        if node["type"] == "definition-ref":
            node = definitions[node["schema_ref"]]
        elif "schema" in node:
            node = node["schema"]
        else:
            return frozenset()
    return frozenset(
        name
        for name, field in node["fields"].items()
        if _schema_hashes_by_value(field["schema"], definitions)
    )


def _refuse_vo_identity(name: str, unique: bool, identifier: bool) -> None:
    if unique:
        raise IncorrectUsageError(
            f"Value Objects cannot contain fields marked 'unique' (field '{name}')"
        )
    if identifier:
        raise IncorrectUsageError(
            f"Value Objects cannot contain fields marked 'identifier' (field '{name}')"
        )


def _validate_vo_fieldspec(name: str, value: FieldSpec) -> None:
    if value._annotated_auto:
        _refuse_vo_auto(name)
    _refuse_vo_identity(name, value.unique, value.identifier)
    if value.transitions is not None:
        _refuse_vo_transitions(name)
    if value.frozen:
        _refuse_vo_frozen(name)


def _refuse_vo_auto(name: str) -> None:
    raise IncorrectUsageError(
        f"Value Objects have no identity, so they cannot contain `auto()` "
        f"(field '{name}')"
    )


def _refuse_vo_frozen(name: str) -> None:
    raise IncorrectUsageError(
        f"Value Objects are immutable, so `frozen` adds nothing. "
        f"Remove `frozen` (field '{name}')"
    )


def _refuse_vo_transitions(name: str) -> None:
    raise IncorrectUsageError(
        f"Value Objects are immutable and cannot have status "
        f"fields with transitions (field '{name}')"
    )


def _validate_vo_declaration(name: str, value: _FieldDeclaration) -> None:
    if value._auto:
        _refuse_vo_auto(name)
    _refuse_vo_identity(
        name,
        bool(value.options.get("unique")),
        bool(value.options.get("identifier")),
    )
    if "transitions" in value.options:
        _refuse_vo_transitions(name)
    if value.options.get("frozen"):
        _refuse_vo_frozen(name)


def _reject_vo_field_constraints(cls: type) -> None:
    for name, value in list(vars(cls).items()):
        if isinstance(value, FieldSpec):
            _validate_vo_fieldspec(name, value)
        elif isinstance(value, _FieldDeclaration):
            _validate_vo_declaration(name, value)
        else:
            refuse_association_field(
                cls.__name__, DomainObjects.VALUE_OBJECT, name, value
            )

    for name, value in inspect.get_annotations(cls).items():
        if isinstance(value, FieldSpec):
            _validate_vo_fieldspec(name, value)


def _vo_descriptor_annotation(descriptor: ValueObjectDescriptor) -> Any:
    return _vo_annotation(
        descriptor.value_object_cls, getattr(descriptor, "required", False)
    )


def _vo_annotation(vo_cls: type | str, required: bool) -> Any:
    refuses_dict = _DescriptorRefusesDict()
    if required:
        return Annotated[cast(Any, vo_cls), refuses_dict]
    pf = PydanticField(default=None)
    # A class name becomes a forward reference, which the domain resolves at
    # ``init()``. ``"Geo" | None`` raises ``TypeError``.
    vo_type = ForwardRef(vo_cls) if isinstance(vo_cls, str) else vo_cls
    return Annotated[vo_type | None, refuses_dict, pf]


class ReadOnlyFields(BaseModel):
    """A model whose list, dict and set field values refuse in-place changes.

    A subclass calls ``_freeze_fields()`` when construction ends. An instance
    from ``model_construct``, a copy from ``copy.copy``, ``copy.deepcopy`` or
    ``model_copy``, and an unpickled instance hold read-only values too.
    """

    # The message of the ``IncorrectUsageError`` that a change raises.
    _immutable_message: ClassVar[str]

    def _freeze_fields(self) -> None:
        freeze_fields(self, self._immutable_message)

    @classmethod
    @override
    def model_construct(
        cls, _fields_set: set[str] | None = None, **values: Any
    ) -> Self:
        built = super().model_construct(_fields_set, **values)
        built._freeze_fields()
        # A message or query sets this in ``__init__``, which did not run.
        object.__setattr__(built, "_initialized", True)
        return built

    @override
    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> Self:
        copied = super().__deepcopy__(memo)
        copied._freeze_fields()
        return copied

    @override
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self:
        # ``update`` values reach the copy without validation.
        copied = super().model_copy(update=update, deep=deep)
        copied._freeze_fields()
        return copied

    @override
    def __setstate__(self, state: dict[Any, Any]) -> None:
        super().__setstate__(state)
        self._freeze_fields()


_VALUE_OBJECT_IMMUTABLE = (
    "Value Objects are immutable and cannot be modified once created"
)


class BaseValueObject(
    Element, ReadOnlyFields, OptionsMixin, metaclass=ElementModelMetaclass
):
    """Base class for value objects, immutable domain elements without identity.

    A value object is defined by its attribute values. Two value objects with
    the same attribute values are equal. Value objects are always embedded in
    aggregates or entities and cannot exist on their own. Setting an attribute
    after construction raises ``IncorrectUsageError``.

    Fields are declared with Python type annotations and optional ``Field``
    constraints. A value object cannot hold an ``identifier`` or ``unique``
    field, or an association (``HasOne``, ``HasMany``).

    Methods decorated with ``@invariant.post`` hold validation rules, checked
    after construction.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other value objects, and creating an instance raises ``NotSupportedError``. |
    | ``part_of`` | ``type`` or ``str`` | ``None`` | The aggregate that owns this value object, as the class or its name. Optional. ``protean ir show`` lists the value object under this aggregate. ``domain.init()`` raises ``ConfigurationError`` when a name matches no aggregate. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this value object. |

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values.

    Raises:
        TypeError: A positional argument is passed.
    """

    element_type: ClassVar[str] = DomainObjects.VALUE_OBJECT
    _immutable_message: ClassVar[str] = _VALUE_OBJECT_IMMUTABLE

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._init_value_object_subclass()

    @classmethod
    def _init_value_object_subclass(cls) -> None:
        refuse_reserved_field_name(cls)
        cls._invariants = defaultdict(dict)
        setattr(cls, _FIELDS, {})

        check_computed_methods(cls)
        # Pydantic reads the annotations after this hook returns.
        cls._resolve_fieldspecs()

    if TYPE_CHECKING:
        # Declared for static checkers only. ``__init_subclass__`` assigns each
        # subclass its own dict, which maps the invariant stage ("post") to the
        # methods by name.
        _invariants: ClassVar[defaultdict[str, dict[str, Callable[..., Any]]]]
        # ``_value_hashed_fields`` caches the fields hashed by value here.
        __value_hashed_fields__: ClassVar[frozenset[str]]
        # Maps each field declared as ``ValueObject("<name>")`` to the name and
        # the descriptor's ``required`` flag.
        __value_object_names__: ClassVar[dict[str, tuple[str, bool]]]

    # ``validate_default`` passes defaults through the field schema like
    # assigned values. The schema then bounds the type of each value that
    # passes validation, and ``__hash__`` relies on that. A subclass instance
    # that the schema keeps can still be unhashable, and ``__hash__`` raises a
    # ``TypeError`` for it.
    model_config = ConfigDict(
        extra="forbid",
        validate_default=True,
        ignored_types=(
            FieldSpec,
            _FieldDeclaration,
            computed,
            ValueObjectField,
            HasOne,
            HasMany,
            Reference,
            str,
            int,
            float,
            bool,
            list,
            dict,
            tuple,
            set,
            type,
        ),
    )

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseValueObject:
            raise NotSupportedError("BaseValueObject cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        """Turn ``ValueObject()`` descriptors and FieldSpec declarations into Pydantic annotations."""
        adopt_mixin_declarations(cls)
        # ``resolve_fieldspecs`` removes the FieldSpec declarations that this
        # check reads.
        _reject_vo_field_constraints(cls)

        own_annots = inspect.get_annotations(cls)
        processed: dict[str, ValueObjectDescriptor] = {}

        for name, value in list(vars(cls).items()):
            if isinstance(value, ValueObjectDescriptor):
                with contextlib.suppress(AttributeError):
                    delattr(cls, name)
                processed[name] = value

        for name, value in list(own_annots.items()):
            if isinstance(value, ValueObjectDescriptor):
                refuse_field_call_on_descriptor(name, value, vars(cls).get(name))
                processed.setdefault(name, value)

        # A subclass inherits its parent's names unless it redeclares the field.
        names = {
            fname: entry
            for fname, entry in getattr(cls, "__value_object_names__", {}).items()
            if fname not in own_annots and fname not in processed
        }
        check_annotations_beside(cls, own_annots, processed)
        for name, descriptor in processed.items():
            own_annots[name] = _vo_descriptor_annotation(descriptor)
            if isinstance(descriptor.value_object_cls, str):
                names[name] = (
                    descriptor.value_object_cls,
                    bool(getattr(descriptor, "required", False)),
                )
        cls.__value_object_names__ = names

        cls.__annotations__ = own_annots

        resolve_fieldspecs(cls)

        # A string annotation (``from __future__ import annotations``) is a
        # FieldSpec only after ``resolve_fieldspecs`` evaluates it.
        for name, spec in getattr(cls, "__protean_field_meta__", {}).items():
            if spec.frozen:
                _refuse_vo_frozen(name)
        refuse_save_time_role(cls, "A value object")

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)

        fields_dict: dict[str, ResolvedField] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        fields_dict.update(computed_fields(cls))
        setattr(cls, _FIELDS, fields_dict)

    @classmethod
    @override
    def __pydantic_on_complete__(cls) -> None:
        # A rebuild resolves forward references and replaces ``model_fields``.
        # An entity's shadow fields hold the resolved fields, so the update
        # happens in place. The class definition calls this hook before
        # ``__pydantic_init_subclass__`` fills the dict.
        super().__pydantic_on_complete__()
        cls._rebind_fields()

    @classmethod
    def _rebind_fields(cls) -> None:
        # ``value_object_from_entity`` keeps a projected ``ValueObject`` or
        # ``HasMany`` field as its descriptor, which holds no field info.
        for fname, field in getattr(cls, _FIELDS, {}).items():
            if isinstance(field, ResolvedField) and not field.computed:
                finfo = cls.model_fields[fname]
                field._bind(finfo, finfo.annotation)

    @classmethod
    def _bind_value_object_name(cls, field_name: str, vo_cls: type) -> None:
        """Point the field declared as ``ValueObject("<name>")`` at ``vo_cls``.

        The class keeps its old schema until ``model_rebuild(force=True)`` runs.
        """
        required = cls.__value_object_names__[field_name][1]
        annotation = _vo_annotation(vo_cls, required)
        # The class-level assignment carries the field's default and
        # ``Field()`` options. Pydantic's own rebuild reads the same attribute.
        assign = cls.__pydantic_fields__[field_name]._original_assignment
        if assign is PydanticUndefined:
            finfo = FieldInfo.from_annotation(annotation)
        else:
            finfo = FieldInfo.from_annotated_attribute(annotation, assign)
            finfo._original_assignment = assign
        cls.__pydantic_fields__[field_name] = finfo

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        if not is_rebuilding_instance(self):
            refuse_init_false(type(self), kwargs)
            fill_time_roles(type(self), kwargs)
        try:
            # ``replace()`` rebuilds this instance only. A value object that a
            # default factory or a validator builds here is new input.
            with rebuilding(active=is_rebuilding()):
                super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
        """Build an instance from ``data`` through the constructor.

        Every field check and default fill runs as in the constructor. Each
        dict on a value object field, or in a list, set or dict of value
        objects, becomes an object of that value object class. A ``from_dict``
        that the nested class overrides runs in create mode only. ``data`` and
        the dicts inside it stay unchanged.

        Rebuild mode also takes ``init=False`` fields. It calls no ``auto``
        generator and fills no time field, so it raises when a time field, or a
        copy of an entity's ``auto()`` field, is absent. The copy of an
        identifier or a unique field takes ``None`` instead. A time field copied
        from an event-sourced aggregate or its entity stays unset. Any other
        absent field takes its default or the value of its factory, and a
        required field with neither raises.

        Args:
            data: The field values, keyed by field name.
            rebuild: Whether ``data`` holds stored values, as ``to_dict()``
                returns them.

        Returns:
            The new instance.

        Raises:
            TypeError: ``data`` is not a dict.
            ValidationError: A value fails a check. Create mode also refuses a
                key that starts with an underscore or names an ``init=False``
                or ``@computed`` field. Rebuild mode refuses every underscore key, and an absent
                value that it does not generate. One error
                holds the failures of the whole tree. It leaves out the field
                checks of the outer class when code of that class, such as a
                validator, raises anything other than ``ValidationError`` on the
                incomplete values.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    @override
    def model_post_init(self, context: Any, /) -> None:
        if self.meta_.abstract is True:
            raise NotSupportedError(
                f"{self.__class__.__name__} class has been marked abstract"
                f" and cannot be instantiated"
            )
        check_held(self.__class__)

        # ``value_object_factory`` records the invariants at registration. A
        # value object class used without registration needs this scan.
        self._discover_invariants()

        fired_codes: list[str] = []
        errors = self._run_invariants("post", fired_codes=fired_codes)
        if errors:
            raise ValidationError(
                errors,
                codes=fired_codes,
                location=type(self).__qualname__,
            )

        self._freeze_fields()
        object.__setattr__(self, "_initialized", True)

    def _discover_invariants(self) -> None:
        _register_invariants(type(self), self._invariants)

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)
        if not getattr(self, "_initialized", False):
            super().__setattr__(name, value)
        else:
            raise IncorrectUsageError(_VALUE_OBJECT_IMMUTABLE)

    def _run_invariants(
        self, stage: str, fired_codes: list[str] | None = None
    ) -> dict[str, list[str]]:
        """Run the invariants of ``stage`` and return their error messages by field.

        When ``fired_codes`` is given, the method appends to it the diagnostic
        code of each failing invariant, for the caller to attach to the raised
        ``ValidationError``. A value object runs only post invariants. A failing
        invariant without an author-supplied ``code=`` adds
        ``VALUE_OBJECT_INVARIANT_FAILED``.
        """
        errors: dict[str, list[str]] = defaultdict(list)
        codes = fired_codes if fired_codes is not None else []

        for invariant_method in self._invariants.get(stage, {}).values():
            try:
                invariant_method(self)
            except ValidationError as err:
                custom = getattr(invariant_method, "_invariant_code", None)
                codes.append(
                    str(custom)
                    if custom is not None
                    else DiagnosticCode.VALUE_OBJECT_INVARIANT_FAILED.value
                )
                # An invariant failure always carries messages keyed by field.
                # The cast narrows the broader ``str | list | dict`` type.
                err_messages = cast("dict[str, list[str]]", err.messages)
                for field_name in err_messages:
                    errors[field_name].extend(err_messages[field_name])

        return dict(errors) if errors else {}

    def replace(self, **kwargs: Any) -> Self:
        """Return a new value object with the given fields replaced.

        Like ``dataclasses.replace()``, the method copies the current field
        values, overlays ``kwargs`` and builds a new instance of the same class.
        The invariants run again on the new instance. Passing ``field=None``
        sets the field to ``None``. Only omitted fields keep their values. A key
        in ``kwargs`` that is not a declared field raises
        ``IncorrectUsageError``. A key that is an ``init=False`` field raises
        ``TypeError``. A key that is a ``@computed`` field, or a dict given for
        a value object field, raises ``ValidationError``. An omitted ``init=False`` field keeps its
        value.
        """
        fields = getattr(self, _FIELDS, {})
        unknown = set(kwargs) - set(fields)
        if unknown:
            raise IncorrectUsageError(
                f"Unknown field(s) for {type(self).__name__}: "
                + ", ".join(sorted(unknown))
            )

        refuse_init_false(type(self), kwargs)
        refuse_computed_values(type(self), kwargs)

        new_data: dict[str, Any] = {}
        for fname in _stored_field_names(type(self)):
            new_data[fname] = kwargs.get(fname, getattr(self, fname))

        # ``from_dict`` would build a dict in ``kwargs``. As a new key it reaches
        # the constructor, which refuses it.
        return build_from_dict(
            type(self), new_data, rebuild=True, new_keys=frozenset(kwargs)
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the field values as a dictionary."""
        result: dict[str, Any] = {}
        for fname, shim in getattr(self, _FIELDS, {}).items():
            result[fname] = shim.as_dict(_field_value(self, fname))
        return result

    @override
    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return False
        # The exact-type check narrows ``other`` for static checkers.
        return self._field_values() == other._field_values()

    @override
    def __hash__(self) -> int:
        # A field whose type is not hashed by value (a list, a dict, a custom
        # type) adds a constant. Its equal values can be unhashable or hash
        # differently. The fields hashed by value still spread the hashes.
        hashed = type(self)._value_hashed_fields()
        parts: list[int] = []
        for fname in _stored_field_names(type(self)):
            if fname not in hashed:
                parts.append(0)
                continue
            value = getattr(self, fname, None)
            try:
                parts.append(hash(value))
            except TypeError as exc:
                raise TypeError(
                    f"{type(self).__name__}.{fname} holds an unhashable value"
                    f" of type {type(value).__name__}"
                ) from exc
        return hash(tuple(parts))

    @classmethod
    def _value_hashed_fields(cls) -> frozenset[str]:
        # Pydantic builds no core schema for a model with unresolved forward
        # references until it rebuilds the model. The first hash reads the
        # schema for that reason.
        # ``cls.__dict__`` keeps a subclass from reusing its parent's names.
        cached: frozenset[str] | None = cls.__dict__.get("__value_hashed_fields__")
        if cached is None:
            cached = _value_hashed_field_names(cls.__pydantic_core_schema__)
            cls.__value_hashed_fields__ = cached
        return cached

    def _field_values(self) -> tuple[Any, ...]:
        # Equality compares raw values. ``to_dict()`` keeps a Decimal's scale,
        # so ``9.99`` and ``9.9900`` would differ as strings.
        return tuple(
            getattr(self, fname, None) for fname in _stored_field_names(type(self))
        )

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    @override
    def __str__(self) -> str:
        return "{} object ({})".format(
            self.__class__.__name__,
            f"{self.to_dict()}",
        )

    def __bool__(self) -> bool:
        return any(
            bool(getattr(self, field_name, None))
            for field_name in _stored_field_names(type(self))
        )


def value_object_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build a value object class from ``element_cls`` and the decorator options.

    The returned class records its ``@invariant`` methods.
    """
    base_cls = BaseValueObject

    element_cls = _derive_element_class(element_cls, base_cls, **opts)

    # ``_derive_element_class`` returns a ``BaseValueObject`` subclass. The cast
    # makes the ``_invariants`` registry visible to static checkers.
    vo_cls = cast(type[BaseValueObject], element_cls)

    _check_part_of_kind(vo_cls)

    _register_invariants(vo_cls, vo_cls._invariants)

    return element_cls


def _resolved_target[T](
    entity_cls: type[Any], key: str, field: Any, target: str | type[T]
) -> type[T]:
    """Return ``target``, or raise ``IncorrectUsageError`` while it is a name string."""
    # A projection can run before ``domain.init()`` replaces a string target
    # with its class: a ``value_object_from_entity()`` call at import time, or
    # a ``ValueObjectFromEntity`` field in a class body.
    if isinstance(target, str):
        raise IncorrectUsageError(
            f"Cannot project {entity_cls.__name__}.{key}: its target "
            f"'{target}' is not resolved yet. Pass the class itself "
            f"to {type(field).__name__}, or project after domain.init()"
        )
    return target


def _project_association(
    entity_cls: type[Any],
    key: str,
    value: HasOne | HasMany,
    annotations: dict[str, Any],
    namespace: dict[str, Any],
) -> Any:
    """Project a ``HasOne`` or ``HasMany`` field onto a value object field.

    The associated entity becomes a value object of its own. The function adds
    the field's annotation and default to ``annotations`` and ``namespace``.
    It returns the descriptor that the projected class records for the field.
    Raises ``IncorrectUsageError`` when the field's target is still a name
    string that the domain has not resolved to a class.
    """
    child_vo_cls = value_object_from_entity(
        _resolved_target(entity_cls, key, value, value.to_cls)
    )
    # The Protean mypy plugin types ``ValueObject(X)`` as ``X | None``, which
    # holds for a field declared in a class body. This call builds the
    # descriptor itself.
    vo_descriptor = cast(
        "ValueObjectField", ValueObjectField(value_object_cls=child_vo_cls)
    )

    if isinstance(value, HasOne):
        annotations[key] = Annotated[child_vo_cls | None, _DescriptorRefusesDict()]
        namespace[key] = None
        return vo_descriptor

    # ``ValueObjectList.__init__`` has an untyped ``content_type`` parameter
    # that defaults to ``str``, so pyright infers ``type[str]``. A ValueObject
    # descriptor is a documented value for a list of value objects. The
    # constructor validates it.
    list_descriptor = ValueObjectList(content_type=vo_descriptor)  # pyright: ignore[reportArgumentType]
    # ``child_vo_cls`` is built at run time. Mypy cannot model a generic
    # subscripted by a local variable and reads it as a type alias attempt.
    annotations[key] = list[child_vo_cls]  # type: ignore[valid-type]
    namespace[key] = PydanticField(default_factory=list)
    return list_descriptor


class _Projection:
    """The classes that stand in for value objects with a ``@computed`` method.

    A class that holds ``@computed`` at any depth gets one projected class, whose
    fields hold plain values. Every other class stays as it is.
    """

    def __init__(self) -> None:
        self._classes: dict[type, type[BaseValueObject]] = {}
        self._building: dict[type, str] = {}
        self._names_itself = False

    def annotation(self, annotation: Any) -> Any:
        """Return ``annotation`` with the projected class in place of each such value object."""
        if find_computed_value_object(annotation) is None:
            return annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseValueObject):
            return self._class_for(annotation)
        origin = get_origin(annotation)
        args = tuple(self.annotation(arg) for arg in get_args(annotation))
        if origin in (Union, UnionType):
            return reduce(or_, args)
        return origin[args]

    def _class_for(self, vo_cls: type[BaseValueObject]) -> Any:
        if vo_cls in self._classes:
            return self._classes[vo_cls]
        if vo_cls in self._building:
            self._names_itself = True
            return ForwardRef(self._building[vo_cls])
        # The number keeps apart two value objects that share a class name.
        self._building[vo_cls] = f"_Projected{len(self._building)}"
        projected = _project(vo_cls, f"{vo_cls.__name__}ValueObject", set(), self)
        self._classes[vo_cls] = projected
        if self._names_itself and len(self._classes) == len(self._building):
            self._bind_own_names()
        return projected

    def _bind_own_names(self) -> None:
        names = {name: self._classes[vo_cls] for vo_cls, name in self._building.items()}
        for projected in names.values():
            projected.model_rebuild(force=True, _types_namespace=names)
            projected._rebind_fields()

    def value(self, value: Any) -> Any:
        """Return ``value`` with an instance of the projected class in place of each original."""
        if isinstance(value, list):
            return [self.value(item) for item in value]
        if isinstance(value, (set, frozenset)):
            return {self.value(item) for item in value}
        if isinstance(value, dict):
            return {key: self.value(item) for key, item in value.items()}
        projected = next(
            (
                self._classes[held]
                for held in type(value).__mro__
                if held in self._classes
            ),
            None,
        )
        if projected is None:
            return value
        return projected.from_dict(value.to_dict(), rebuild=True)

    def field(self, finfo: FieldInfo) -> FieldInfo:
        """Return ``finfo`` with a projected annotation and default, or as it is when nothing changes."""
        annotation = self.annotation(finfo.annotation)
        if annotation is finfo.annotation:
            return finfo
        projected = copy.copy(finfo)
        projected.annotation = annotation
        if finfo.default is not PydanticUndefined:
            projected.default = self.value(finfo.default)
        if finfo.default_factory is not None:
            factory = cast(Any, finfo.default_factory)
            projected.default_factory = lambda: self.value(factory())
        return projected

    def descriptor(self, field: ValueObjectField) -> ValueObjectField:
        """Return a ``ValueObject`` field of the projected class, or ``field`` when nothing changes."""
        projected = self.annotation(field.value_object_cls)
        if projected is field.value_object_cls:
            return field
        copied = ValueObjectField(value_object_cls=projected, required=field.required)
        copied.field_name = field.field_name
        copied.attribute_name = field.attribute_name
        return copied


def _project_value_object_field(
    entity_cls: type[Any],
    key: str,
    value: ValueObjectField,
    annotations: dict[str, Any],
    namespace: dict[str, Any],
    projection: _Projection,
) -> ValueObjectField:
    """Project a ``ValueObject`` field, keeping its ``required`` flag.

    It returns the descriptor that the projected class records for the field.
    Raises ``IncorrectUsageError`` when the field's value object class is
    still a name string that the domain has not resolved to a class.
    """
    _resolved_target(entity_cls, key, value, value.value_object_cls)
    descriptor = projection.descriptor(value)
    vo_cls = cast(Any, descriptor.value_object_cls)
    refuses_dict = _DescriptorRefusesDict()
    if getattr(value, "required", False):
        annotations[key] = Annotated[vo_cls, refuses_dict]
    else:
        annotations[key] = Annotated[vo_cls | None, refuses_dict]
        namespace[key] = None
    return descriptor


def _projected_info(
    field: ResolvedField, model_info: FieldInfo | None
) -> FieldInfo | None:
    """Return the ``FieldInfo`` to project ``field`` from.

    A ``@computed`` field is no model field, so it has no ``model_info``.
    """
    return field._field_info if field.computed else model_info


def _project_resolved_field(
    entity_cls: type[Any],
    key: str,
    value: ResolvedField,
    finfo: FieldInfo,
    annotations: dict[str, Any],
    namespace: dict[str, Any],
    projection: _Projection,
    time_role: bool = False,
) -> None:
    """Project a plain field with its annotation and default.

    A ``@computed`` field becomes a plain field of its return type.

    ``time_role`` marks a ``timestamp()`` field. Its copy accepts ``None``,
    because an event-sourced aggregate holds an unset time role as ``None``.
    """
    # A custom field (built by ``Custom``) needs its Pydantic metadata and its
    # kind marker on the projected field, and ``custom_field_declaration``
    # builds both. Without the metadata, the projection fails when Pydantic
    # builds the schema. Without the marker, the projected field is classified
    # ``standard`` and a live custom instance reaches the adapter.
    finfo = projection.field(finfo)
    if value.field_kind == "custom":
        annotations[key], namespace[key] = custom_field_declaration(finfo)
        return
    metadata = _copied_metadata(entity_cls, key, value, finfo)
    annotations[key] = (
        Annotated[finfo.annotation, *metadata] if metadata else finfo.annotation
    )
    if time_role:
        annotations[key] = annotations[key] | None
        namespace[key] = None
    elif finfo.default is not PydanticUndefined:
        namespace[key] = finfo.default
    elif finfo.default_factory is not None:
        namespace[key] = PydanticField(
            default_factory=finfo.default_factory,
            json_schema_extra=_copied_marker(value),
        )


def _copied_metadata(
    entity_cls: type[Any], key: str, value: ResolvedField, finfo: FieldInfo
) -> list[Any]:
    """Return the constraints, readers and converters that the copy of ``value`` takes from it."""
    # The copy class builds no field spec, so it takes the source's
    # ``min_length``, the item floor of a mixin field and the readers here.
    metadata: list[Any] = []
    if item_floor := _item_floor(finfo):
        metadata.append(item_floor)
    if value.min_length is not None:
        metadata.append(PydanticField(min_length=value.min_length))
    metadata.extend(_copied_readers(entity_cls, key, value, finfo))
    # Without the converter, Pydantic refuses a plain class and checks a dataclass
    # by its own fields. A field that accepts ``None`` and a list, set or dict
    # field carry the converter in the annotation.
    metadata.extend(item for item in finfo.metadata if isinstance(item, Conversion))
    return metadata


def _copied_readers(
    entity_cls: type[Any], key: str, value: ResolvedField, finfo: FieldInfo
) -> list[Any]:
    """Return the text readers, UTC validators and time reader that the copy of ``value`` takes."""
    # Without the text readers, the base64 text of the source's ``to_dict()``
    # reads as UTF-8 bytes, Pydantic refuses datetime text with seconds in the
    # offset, and the ``Literal`` of a ``choices`` field refuses the text of a
    # choice, and the value of a member whose Enum subclasses neither ``int`` nor
    # ``str``. The copy takes the UTC validators and the time reader only from a
    # source that has them, because a bare annotation on a plain mixin keeps a
    # ``datetime`` as given and accepts an aware ``time``.
    readers: list[Any] = []
    if base64_reader := _base64_reader(finfo.annotation):
        readers.append(BeforeValidator(base64_reader))
    if utc := utc_validators(finfo):
        readers.extend(utc)
    elif isoformat_reader := _isoformat_reader(finfo.annotation):
        readers.append(BeforeValidator(isoformat_reader))
    if not _refuses_choice_text(entity_cls, key, value) and (
        literal_reader := _literal_reader(finfo.annotation)
    ):
        readers.append(BeforeValidator(literal_reader))
    if time_validator := naive_time_validator(finfo):
        readers.append(time_validator)
    elif late_check := _late_time_check(finfo):
        readers.append(late_check)
    return readers


def _refuses_choice_text(entity_cls: type[Any], key: str, value: ResolvedField) -> bool:
    """Return whether ``value`` is a ``Status`` field, or a list of ``Status`` items that takes no text for a value that is no ``str``."""
    if value.field_kind == "status":
        return True
    spec: FieldSpec | None = (
        value.spec
        if isinstance(value, ComputedField)
        else getattr(entity_cls, "__protean_field_meta__", {}).get(key)
    )
    return spec is not None and _status_items_refuse_text(spec)


def _copied_marker(source: ResolvedField) -> dict[str, Any] | None:
    """Return the ``json_schema_extra`` that marks a copy of ``source``, or ``None`` when it needs no mark."""
    if source.field_kind == "custom":
        return {"field_kind": "custom"}
    if source._auto_generated and source.identifier:
        return {"_added_id_copy": True}
    return None


def _make_identity_fields_optional(
    entity_cls: type[Any],
    annotations: dict[str, Any],
    namespace: dict[str, Any],
) -> None:
    """Make projected identifier and unique fields optional with a ``None`` default.

    Identifier and unique fields carry identity, which a value object lacks.
    """
    container_fields = get_fields(entity_cls)
    for key in list(annotations.keys()):
        field_obj = container_fields.get(key)
        if isinstance(field_obj, ResolvedField) and (
            field_obj.identifier or field_obj.unique
        ):
            metadata = getattr(annotations[key], "__metadata__", ())
            annotations[key] = annotations[key] | None
            if any(isinstance(item, _LateTimeCheck) for item in metadata):
                # ``Domain.init()`` reads the marker from the field, and not from
                # a member of the union.
                annotations[key] = Annotated[annotations[key], _LateTimeCheck()]
            # A bare ``None`` would discard the marker that
            # ``_project_resolved_field`` carried over.
            namespace[key] = PydanticField(
                default=None, json_schema_extra=_copied_marker(field_obj)
            )


def project_resolved_names(cls: type[BaseValueObject]) -> bool:
    """Project the fields of ``cls`` whose value object was still a name when Protean made ``cls`` from an entity.

    Returns whether a field changed. The caller then rebuilds ``cls``.
    """
    if COPIED_FROM not in vars(cls):
        return False
    projection = _Projection()
    changed = {
        name: projected
        for name, finfo in cls.model_fields.items()
        if (projected := projection.field(finfo)) is not finfo
    }
    cls.model_fields.update(changed)
    declared = getattr(cls, _FIELDS)
    for name in changed:
        if isinstance(declared[name], ValueObjectField):
            declared[name] = projection.descriptor(declared[name])
    return bool(changed)


def value_object_from_entity(
    entity_cls: type[Any],
    name: str | None = None,
    exclude: set[str] | None = None,
) -> type[BaseValueObject]:
    """Create a value object class whose fields mirror ``entity_cls``.

    Commands and events use the class to carry an entity's fields without a
    hand-copied field list.

    Args:
        entity_cls: The entity or aggregate class to project.
        name: The generated class name. Defaults to ``{EntityName}ValueObject``.
        exclude: Field names to leave out of the value object.

    Raises:
        IncorrectUsageError: A projected ``HasOne``, ``HasMany`` or
            ``ValueObject`` field still names its target as a string, because
            the domain has not resolved it yet.
    """
    return _project(
        entity_cls,
        name or f"{entity_cls.__name__}ValueObject",
        exclude or set(),
        _Projection(),
    )


def _project(
    entity_cls: type[Any], vo_name: str, exclude: set[str], projection: _Projection
) -> type[BaseValueObject]:
    """Build the value object class ``vo_name`` from the fields of ``entity_cls``."""
    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {}
    # ValueObjectList is lazily imported above; use Any in the annotation
    # to avoid referencing it at module-import time.
    association_descriptors: dict[str, Any] = {}
    model_field_info = getattr(entity_cls, "model_fields", {})
    time_roles = set(time_role_fields(entity_cls))

    for key, value in get_fields(entity_cls).items():
        if key in exclude or isinstance(value, Reference) or key.startswith("_"):
            continue

        if isinstance(value, (HasOne, HasMany)):
            association_descriptors[key] = _project_association(
                entity_cls, key, value, annotations, namespace
            )
        elif isinstance(value, ValueObjectField):
            association_descriptors[key] = _project_value_object_field(
                entity_cls, key, value, annotations, namespace, projection
            )
        elif isinstance(value, ResolvedField):
            finfo = _projected_info(value, model_field_info.get(key))
            if finfo:
                _project_resolved_field(
                    entity_cls,
                    key,
                    value,
                    finfo,
                    annotations,
                    namespace,
                    projection,
                    key in time_roles,
                )

    _make_identity_fields_optional(entity_cls, annotations, namespace)

    ns = {"__annotations__": annotations, **namespace, FRAMEWORK_BUILT: True}
    value_object_cls = type(vo_name, (BaseValueObject,), ns)
    setattr(value_object_cls, COPIED_FROM, entity_cls)

    cf = getattr(value_object_cls, _FIELDS, {})
    cf.update(association_descriptors)
    setattr(value_object_cls, _FIELDS, cf)

    return value_object_cls
