"""The projection base class and the factory that registers a projection."""

import inspect
import logging
import threading
import types
import typing
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

from pydantic import BaseModel, ConfigDict, PrivateAttr
from pydantic import ValidationError as PydanticValidationError

from protean.core.entity import (
    _add_missing_required_errors,
    _assign_descriptor_values,
    _EntityState,
    _init_value_object_shadows,
    _pop_init_context,
    _raise_descriptor_failures,
    _rebuild_value_objects,
    _split_init_values,
    _value_object_shadow_names,
    _write_shadow_values,
    check_status_assignment,
    refuse_frozen_assignment,
)
from protean.core.index import reject_raw_indexes
from protean.exceptions import (
    IncorrectUsageError,
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, HasOne, Reference, ValueObject
from protean.fields.association import Association
from protean.fields.resolved import (
    ResolvedField,
    pydantic_errors_and_codes,
    validation_error_from_pydantic,
)
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    fill_time_roles,
    is_rebuilding,
    rebuilding,
    refuse_field_call_on_descriptor,
    refuse_init_false,
    resolve_fieldspecs,
)
from protean.utils import (
    DomainObjects,
    _derive_element_class,
    _refuse_positional,
    _reject_invariants,
    inflection,
)
from protean.utils.class_form import ElementModelMetaclass, check_held
from protean.utils.container import (
    SCHEMA_NAME_MOVED,
    DerivedDefault,
    Element,
    OptionsMixin,
)
from protean.utils.from_dict import build_from_dict
from protean.utils.reflection import (
    _FIELDS,
    _ID_FIELD_NAME,
    attributes,
    fields,
    id_field,
)

if TYPE_CHECKING:
    from protean.core.index import Index
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# A thread-local stack carries the init context (shadow kwargs) from
# ``__init__`` to ``model_post_init``. Pydantic's ``super().__init__()`` runs
# between the two and clears ``__dict__``. The instance therefore cannot hold
# the context.
_projection_init_context: threading.local = threading.local()


def _vo_shadow_field_names(projection_cls: type[Any]) -> set[str]:
    """Return the shadow field names of the projection's ``ValueObject`` fields.

    ``__init__`` takes only these names out of its values. An unknown keyword
    still reaches Pydantic, which rejects it.
    """
    names: set[str] = set()
    for fobj in getattr(projection_cls, _FIELDS, {}).values():
        if isinstance(fobj, ValueObject):
            names |= _value_object_shadow_names(fobj)
    return names


class BaseProjection(Element, BaseModel, OptionsMixin, metaclass=ElementModelMetaclass):
    """Base class for projections, read-optimized views that projectors update from events.

    Projections are mutable. Two projections are equal when their
    identifiers are equal. They accept basic field types and ``ValueObject``
    fields. ``Reference``, ``HasOne`` and ``HasMany`` fields are not allowed.
    Every projection must have exactly one field marked ``identifier=True``.
    Each attribute of a ``ValueObject`` field can be queried on its own. See
    the Projections guide for storage and querying.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | The class is a base for other projections. It needs no identifier and cannot be instantiated. |
    | ``cache`` | ``str`` | ``None`` | The cache that stores the projection, by its name in the cache config. When set, it replaces ``database``. |
    | ``externally_populated`` | ``bool`` | ``False`` | A subscriber or event handler fills the projection, instead of a ``@projector`` in this domain. Turns off the ``PROJECTION_WITHOUT_PROJECTOR`` check. |
    | ``indexes`` | ``tuple`` | ``()`` | ``Index`` declarations for the persistence layer. A raw SQL index from ``Index.from_sql`` raises ``IncorrectUsageError``, because it belongs in a database model's ``indexes``. |
    | ``order_by`` | ``tuple`` | ``()`` | The default sort of the projection's queries: field names or attribute names, each with an optional leading ``-`` for descending order. A query with no ``order_by()`` call sorts by it, and an ``order_by()`` call with at least one field replaces it. ``Domain.init()`` raises ``IncorrectUsageError`` for a value that is not a tuple or list, for a name that is neither a field nor an attribute, and for a value object, list or dict field. |
    | ``database`` | ``str`` | ``"default"`` | The ``[databases.*]`` entry that persists the projection. |
    | ``schema_name`` | ``str`` | Class name in snake case | The table or collection name Protean derives and stores on ``meta_``. A database model's ``schema_name`` sets the table name, and passing ``schema_name`` here raises ``ConfigurationError``. |
    | ``limit`` | ``int`` | ``100`` | The most results a query returns when it sets no limit of its own. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this projection. |

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values for the projection.

    Raises:
        TypeError: A positional argument is passed.
        ValidationError: A field value fails validation, or a required field
            has no value.

    Example::

        @domain.projection
        class OrderSummary(BaseProjection):
            order_id = Identifier(identifier=True)
            customer_name = String(max_length=100)
            total_amount = Float()
            status = String(max_length=20)
            shipping_address = ValueObject(Address)
    """

    element_type: ClassVar[str] = DomainObjects.PROJECTION

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            cache: str | None = None,
            externally_populated: bool = False,
            indexes: "tuple[Index, ...]" = (),
            order_by: tuple[str, ...] = (),
            database: str = "default",
            limit: int | None = 100,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._init_projection_subclass()

    @classmethod
    def _init_projection_subclass(cls) -> None:
        _reject_invariants(cls, cls.element_type)
        setattr(cls, _FIELDS, {})

        # Resolve FieldSpec declarations before Pydantic processes annotations
        cls._resolve_fieldspecs()
        cls.__validate_for_basic_field_types()

    model_config = ConfigDict(
        validate_assignment=True,
        validate_default=True,
        extra="forbid",
        ignored_types=(
            HasOne,
            HasMany,
            Reference,
            ValueObject,
            FieldSpec,
            _FieldDeclaration,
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

    _initialized: bool = PrivateAttr(default=False)
    _state: _EntityState = PrivateAttr(default_factory=_EntityState)

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseProjection:
            raise NotSupportedError("BaseProjection cannot be instantiated")
        # Here and not in ``__init__``, so ``model_construct`` checks too.
        if not cls.meta_.abstract:
            check_held(cls)
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("cache", None),
        ("externally_populated", False),
        ("indexes", ()),
        ("order_by", ()),
        ("database", "default"),
        (
            "schema_name",
            DerivedDefault(lambda cls: inflection.underscore(cls.__name__)),
        ),
        ("limit", 100),
        ("suppress_checks", ()),
    ]

    _renamed_options: ClassVar[Mapping[str, str]] = {"provider": "database"}
    _moved_options: ClassVar[Mapping[str, str]] = SCHEMA_NAME_MOVED

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        # Python puts the value of ``field: ValueObject(Email)`` into
        # ``__annotations__``, outside ``vars(cls)``. Pydantic and
        # ``__pydantic_init_subclass__`` look for descriptors in ``vars(cls)``,
        # so the loop moves them there. ``setattr`` does not call
        # ``__set_name__``, so the loop calls it.
        #
        # In the typed-annotation style (``total: Money | None =
        # ValueObject(Money)``) the descriptor is already in ``vars(cls)``, but
        # the annotation stays. Pydantic would build a plain model field from
        # it that shadows the descriptor, so the loop drops that annotation too.
        own_annots = inspect.get_annotations(cls)
        namespace = vars(cls)
        to_remove: list[str] = []
        for name, value in list(own_annots.items()):
            if isinstance(value, ValueObject):
                refuse_field_call_on_descriptor(name, value, namespace.get(name))
                setattr(cls, name, value)
                value.__set_name__(cls, name)
                to_remove.append(name)
            elif isinstance(namespace.get(name), ValueObject):
                to_remove.append(name)
        if to_remove:
            annots = dict(own_annots)
            for name in to_remove:
                del annots[name]
            cls.__annotations__ = annots

        resolve_fieldspecs(cls)

    @classmethod
    def __validate_for_basic_field_types(cls) -> None:
        """Raise ``IncorrectUsageError`` for a ``Reference``, ``HasOne`` or ``HasMany`` field.

        A ``ValueObject`` field is allowed, because its shadow fields store it flat.
        """
        for field_name, field_obj in vars(cls).items():
            if isinstance(field_obj, (Reference, Association)):
                raise IncorrectUsageError(
                    f"Projections can only contain basic field types and ValueObjects. "
                    f"Remove {field_name} ({field_obj.__class__.__name__}) from class {cls.__name__}"
                )

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)

        fields_dict: dict[str, ResolvedField | ValueObject] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)

        # Add ValueObject descriptors from the full MRO so that
        # reflection utilities (attributes, value_object_fields, etc.) work.
        for klass in cls.__mro__:
            for name, attr in vars(klass).items():
                if isinstance(attr, ValueObject) and name not in fields_dict:
                    fields_dict[name] = attr

        setattr(cls, _FIELDS, fields_dict)

        if not cls.meta_.abstract:
            cls.__track_id_field()

    @classmethod
    def __track_id_field(cls) -> None:
        _track_projection_id_field(cls)

    @staticmethod
    def _is_vo_descriptor(klass: type, name: str) -> bool:
        for mro_cls in klass.__mro__:
            if name in vars(mro_cls) and isinstance(vars(mro_cls)[name], ValueObject):
                return True
        return False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        # Check ``abstract`` before Pydantic validates. An abstract class can
        # lack fields, and Pydantic would then raise a misleading error.
        if self.meta_.abstract is True:
            raise NotSupportedError(
                f"{self.__class__.__name__} class has been marked abstract"
                f" and cannot be instantiated"
            )

        if not is_rebuilding():
            refuse_init_false(type(self), kwargs)
            # A load keeps the stored values, so a value stored before the
            # field existed leaves the field unset.
            fill_time_roles(type(self), kwargs)

        # Protean generates shadow fields such as ``address_street``. They and
        # the ``ValueObject`` values must not reach Pydantic's ``__init__``,
        # because ``extra="forbid"`` rejects them.
        projection_cls = type(self)
        values = _split_init_values(
            kwargs,
            _vo_shadow_field_names(projection_cls),
            lambda name: self._is_vo_descriptor(projection_cls, name),
        )

        stack: list[dict[str, Any]] = getattr(_projection_init_context, "stack", [])
        depth_before_init = len(stack)
        stack.append(
            {
                "descriptor_kwargs": values.descriptor_kwargs,
                "shadow_kwargs": values.shadow_kwargs,
            }
        )
        _projection_init_context.stack = stack

        # Raise the Pydantic errors and the missing required value objects
        # together.
        collected_errors: dict[str, list[str]] = {}
        collected_codes: list[str] = []

        try:
            super().__init__(**values.kwargs)
        except PydanticValidationError as e:
            collected_errors, collected_codes = pydantic_errors_and_codes(e, type(self))
        finally:
            # ``model_post_init`` pops this call's entry on a successful init.
            # When Pydantic validation raises before it runs, the entry is left
            # behind. Truncate to the pre-push depth so this call's entry is
            # balanced, without popping a parent's entry or double-popping one
            # ``model_post_init`` already removed.
            del stack[depth_before_init:]

        _add_missing_required_errors(
            projection_cls,
            values.descriptor_kwargs,
            values.shadow_kwargs,
            collected_errors,
        )

        if collected_errors:
            raise ValidationError(collected_errors, codes=collected_codes)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Build an instance from ``data`` through the constructor, in create mode.

        Every field check and default fill runs as in the constructor. Each
        dict on a value object field, or in a list, set or dict of value
        objects, is built through its class's ``from_dict``. ``data`` and the
        dicts inside it stay unchanged.

        Args:
            data: The field values, keyed by field name.

        Returns:
            The new instance.

        Raises:
            TypeError: ``data`` is not a dict.
            ValidationError: A key starts with an underscore or names an
                ``init=False`` field, or a value fails a check. One error holds
                the failures of the whole tree.
        """
        return build_from_dict(cls, data)

    @classmethod
    def _rebuild_from_values(cls, **values: Any) -> Self:
        """Build an instance from framework-held values, ``init=False`` fields included.

        Every element built during the call, such as an embedded value object,
        takes its ``init=False`` fields too.
        """
        with rebuilding():
            return cls(**values)

    @override
    def model_post_init(self, context: Any, /) -> None:
        ctx = _pop_init_context(_projection_init_context)
        descriptor_kwargs: dict[str, Any] = ctx["descriptor_kwargs"]
        shadow_kwargs: dict[str, Any] = ctx["shadow_kwargs"]

        _write_shadow_values(self, shadow_kwargs)
        failures: list[tuple[str, ValidationError]] = []
        _rebuild_value_objects(self, descriptor_kwargs, shadow_kwargs, failures)
        _assign_descriptor_values(self, descriptor_kwargs, failures)
        _raise_descriptor_failures(self, failures, descriptor_kwargs, shadow_kwargs)

        _init_value_object_shadows(self)

        self._initialized = True

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        if name in self.__class__.model_fields and getattr(self, "_initialized", False):
            refuse_frozen_assignment(self, name)
            id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
            if name == id_field_name:
                existing = getattr(self, name, None)
                if existing is not None and value != existing:
                    raise InvalidOperationError(
                        "Identifiers cannot be changed once set"
                    )

            check_status_assignment(self, name, getattr(self, name, None), value)
            try:
                super().__setattr__(name, value)
            except PydanticValidationError as e:
                raise validation_error_from_pydantic(e, type(self)) from e

            # Mark projection as changed so repository persists updates
            self._state.mark_changed()
        elif getattr(self, "_initialized", False) and self._is_vo_descriptor(
            type(self), name
        ):
            # ``object.__setattr__`` runs the ``ValueObject`` descriptor and
            # bypasses Pydantic.
            object.__setattr__(self, name, value)
            self._state.mark_changed()
        else:
            super().__setattr__(name, value)

    @override
    def __delattr__(self, name: str) -> None:
        if name in type(self).model_fields and getattr(self, "_initialized", False):
            refuse_frozen_assignment(self, name)
        super().__delattr__(name)

    @override
    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return False

        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        if id_field_name is None:
            return False

        return bool(getattr(self, id_field_name) == getattr(other, id_field_name))

    @override
    def __hash__(self) -> int:
        id_field_name = getattr(self.__class__, _ID_FIELD_NAME, None)
        if id_field_name is None:
            return id(self)
        return hash(getattr(self, id_field_name))

    def to_dict(self) -> dict[str, Any]:
        """Return the field values as a dict, with ``ValueObject`` fields in their ``as_dict()`` form."""
        result: dict[str, Any] = {}
        for fname, shim in getattr(self, _FIELDS, {}).items():
            value = getattr(self, fname, None)
            result[fname] = shim.as_dict(value)
        return result

    @property
    def state_(self) -> _EntityState:
        """Return the projection's lifecycle state."""
        return self._state

    @state_.setter
    def state_(self, value: _EntityState) -> None:
        self._state = value

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: {self}>"

    @override
    def __str__(self) -> str:
        return "{} object ({})".format(
            self.__class__.__name__,
            f"{self.to_dict()}",
        )


def _track_projection_id_field(cls: type) -> None:
    """Record the name of the field marked ``identifier=True`` on projection *cls*.

    Raises ``NotSupportedError`` when more than one field is marked.
    """
    id_fields = [
        field
        for _, field in getattr(cls, _FIELDS, {}).items()
        if getattr(field, "identifier", False)
    ]

    if len(id_fields) > 1:
        names = ", ".join(field.field_name for field in id_fields)
        raise NotSupportedError(
            {
                "_projection": [
                    (
                        f"Multiple identifier fields found in projection {cls.__name__}: "
                        f"{names}. Only one identifier field is allowed. To key a row "
                        "on both values, use one identifier field built from them."
                    )
                ]
            }
        )
    if id_fields:
        setattr(cls, _ID_FIELD_NAME, id_fields[0].field_name)


def projection_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build a projection class from ``element_cls`` and the decorator options.

    A negative ``limit`` becomes ``None``. A ``cache`` option clears ``database``.

    Raises:
        IncorrectUsageError: The projection is not abstract and has no
            identifier, or it is not abstract, is stored in a cache, and its
            identifier is assigned by a database (``increment=True``).
        NotSupportedError: The projection names neither a database nor a cache.
    """
    if "limit" in opts and opts["limit"] is not None and opts["limit"] < 0:
        opts["limit"] = None

    base_cls = BaseProjection

    element_cls = _derive_element_class(element_cls, base_cls, **opts)
    reject_raw_indexes(element_cls)

    # ``_derive_element_class`` returns a ``BaseProjection`` subclass. The cast
    # shows ``meta_`` to the type checker.
    projection_cls = cast(type[BaseProjection], element_cls)

    if not projection_cls.meta_.abstract:
        # A subclass of an abstract projection skipped the count check at class
        # creation, and it can inherit the identifier marker of its base. So the
        # check runs again here, whether or not the marker is set.
        _track_projection_id_field(projection_cls)

        if not hasattr(projection_cls, _ID_FIELD_NAME):
            raise IncorrectUsageError(
                f"Projection `{projection_cls.__name__}` needs to have at least one identifier"
            )

    if not (projection_cls.meta_.database or projection_cls.meta_.cache):
        raise NotSupportedError(
            f"{projection_cls.__name__} projection needs to have either a database or a cache provider"
        )

    if projection_cls.meta_.cache:
        projection_cls.meta_.database = None
        if not projection_cls.meta_.abstract:
            _check_cache_identifier(projection_cls)

    return element_cls


def _check_cache_identifier(projection_cls: type[BaseProjection]) -> None:
    # A cache never assigns an identifier, so a database-assigned one stays
    # `None` and every entry is written under the same key.
    id_f = id_field(projection_cls)
    if id_f is not None and getattr(id_f, "increment", False):
        raise IncorrectUsageError(
            f"Projection `{projection_cls.__name__}` is stored in a cache, so its "
            f"identifier `{id_f.field_name}` cannot be assigned by a database "
            "(`increment=True`). Use `Auto(identifier=True)` so that it is "
            "generated, or declare it as `Identifier(identifier=True)` and pass "
            "the identifier when you create the projection."
        )


def validate_order_by(projection_cls: type[BaseProjection]) -> None:
    """Validate the ``order_by`` option of a projection.

    Call it after the projection's string references are resolved, as
    ``Domain.init()`` does. Before then, the attributes of a value object field
    are unknown.

    Raises:
        IncorrectUsageError: ``order_by`` is not a tuple or list, or an entry is
            not a field name or attribute name with an optional leading ``-``,
            or an entry names a value object field, a list field or a dict
            field.
    """
    order_by = getattr(projection_cls.meta_, "order_by", ())
    name = projection_cls.__name__

    if not isinstance(order_by, (tuple, list)):
        raise IncorrectUsageError(
            f"`order_by` on projection '{name}' takes a tuple or list of field "
            f"names, got {type(order_by).__name__}: {order_by!r}."
        )

    # Returning here keeps a projection without the option from resolving its
    # fields.
    if not order_by:
        return

    for entry in order_by:
        if not isinstance(entry, str):
            raise IncorrectUsageError(
                f"`order_by` on projection '{name}' takes field names, got "
                f"{type(entry).__name__}: {entry!r}."
            )
        _check_sort_field(projection_cls, entry)


def _check_sort_field(projection_cls: type[BaseProjection], entry: str) -> None:
    """Raise ``IncorrectUsageError`` unless ``entry`` names a sortable attribute."""
    name = projection_cls.__name__
    key = entry.removeprefix("-")
    projection_fields = fields(projection_cls)
    projection_attributes = attributes(projection_cls)

    value_object_field = projection_fields.get(key)
    if isinstance(value_object_field, ValueObject):
        # A value object field stores one attribute per value object field, and
        # no attribute under its own name.
        shadow_names = sorted(
            shadow.attribute_name
            for _, shadow in value_object_field.get_shadow_fields()
            if shadow.attribute_name is not None
        )
        raise IncorrectUsageError(
            f"`order_by` on projection '{name}' names '{entry}', a value object "
            f"field. Sort by one of its attributes: {', '.join(shadow_names)}."
        )

    if key in projection_fields:
        target = projection_attributes.get(
            projection_fields[key].get_attribute_name() or ""
        )
    else:
        target = projection_attributes.get(key)

    if target is None:
        raise IncorrectUsageError(
            f"`order_by` on projection '{name}' names '{entry}', which is "
            f"neither a field nor an attribute of the projection."
        )

    # An attribute of a value object field holds the value object's own field.
    if _is_container_field(getattr(target, "field_obj", target)):
        raise IncorrectUsageError(
            f"`order_by` on projection '{name}' names '{entry}', a list or dict "
            f"field, which has no sort order."
        )


def _is_container_field(field_obj: Any) -> bool:
    """Return ``True`` when ``field_obj`` holds a list or a dict."""
    if not isinstance(field_obj, ResolvedField):
        return False
    python_type: Any = field_obj._python_type
    members = (
        typing.get_args(python_type)
        if typing.get_origin(python_type) in (types.UnionType, typing.Union)
        else (python_type,)
    )
    return any(
        (typing.get_origin(member) or member) in (list, dict) for member in members
    )
