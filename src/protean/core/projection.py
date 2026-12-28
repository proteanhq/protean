"""The projection base class and the factory that registers a projection."""

import inspect
import logging
import threading
import types
import typing
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

from pydantic import BaseModel, ConfigDict, PrivateAttr
from pydantic import ValidationError as PydanticValidationError

from protean.core.entity import (
    _add_missing_required_errors,
    _assign_descriptor_values,
    _collect_identity_overflow,
    _EntityState,
    _merge_validation_error,
    _pop_flattened_value_object_keys,
    _pop_init_context,
    _raise_descriptor_failures,
    _refuse_flattened_value_object_name,
    _split_init_values,
    check_status_assignment,
    inject_id_when_undeclared,
    refuse_frozen_assignment,
)
from protean.core.index import refuse_unbounded_key_strings, reject_raw_indexes
from protean.exceptions import (
    IncorrectUsageError,
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, HasOne, Reference, ValueObject
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    check_computed_methods,
    computed_fields,
    refuse_computed_assignment,
    without_computed,
)
from protean.fields.legal_types import refuse_association_field
from protean.fields.resolved import (
    ResolvedField,
    generated_identity_overflow,
    pydantic_errors_and_codes,
    validation_error_from_pydantic,
)
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    adopt_mixin_declarations,
    check_annotations_beside,
    deferred_fields,
    fill_time_roles,
    is_rebuilding,
    refuse_field_call_on_descriptor,
    refuse_init_false,
    resolve_fieldspecs,
)
from protean.fields.tracked import bind, bind_fields, is_tracked
from protean.utils import (
    DomainObjects,
    _declares_identifier,
    _derive_element_class,
    _refuse_positional,
    _reject_invariants,
    id_without_identifier_role_message,
    inflection,
    refuse_id_without_identifier_role,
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
    _field_value,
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


class BaseProjection(Element, BaseModel, OptionsMixin, metaclass=ElementModelMetaclass):
    """Base class for projections, read-optimized views that projectors update from events.

    Projections are mutable. Two projections are equal when their
    identifiers are equal. They accept basic field types and ``ValueObject``
    fields. ``Reference``, ``HasOne`` and ``HasMany`` fields are not allowed.
    A projection has exactly one identifier. It declares at most one field
    marked ``identifier=True``, and a projection that declares none gets an
    added ``id`` field. A field named ``id`` is always the identifier.
    Each attribute of a ``ValueObject`` field can be queried on its own. See
    the Projections guide for storage and querying.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | The class is a base for other projections. It cannot be instantiated. Set as a class keyword, or with ``@domain.projection(abstract=True)`` on a plain class, it gets no added ``id``. |
    | ``cache`` | ``str`` | ``None`` | The cache that stores the projection, by its name in the cache config. When set, it replaces ``database``. |
    | ``externally_populated`` | ``bool`` | ``False`` | A subscriber or event handler fills the projection, instead of a ``@projector`` in this domain. Turns off the ``PROJECTION_WITHOUT_PROJECTOR`` check. |
    | ``indexes`` | ``tuple`` | ``()`` | ``Index`` declarations for the persistence layer. A raw SQL index from ``Index.from_sql`` raises ``IncorrectUsageError``, because it belongs in a database model's ``indexes``. |
    | ``order_by`` | ``tuple`` | ``()`` | The default sort of the projection's queries: field names, or paths into a value object field such as ``ship__city``, each with an optional leading ``-`` for descending order. A query with no ``order_by()`` call sorts by it, and an ``order_by()`` call with at least one field replaces it. ``Domain.init()`` raises ``IncorrectUsageError`` for a value that is not a tuple or list, for any other name, and for a value object, list or dict field. |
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
            order_id: OrderId = field(identifier=True, max_length=36)
            customer_name: str = field(max_length=100)
            total_amount: float
            status: str = field(max_length=20)
            shipping_address: Address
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
        _reject_invariants(cls, DomainObjects.PROJECTION)
        setattr(cls, _FIELDS, {})

        check_computed_methods(cls)
        # Resolve FieldSpec declarations before Pydantic processes annotations
        cls._resolve_fieldspecs()
        cls.__validate_for_basic_field_types()

        _refuse_identifier_on_plain_base(cls)
        refuse_id_without_identifier_role(
            cls.__name__,
            {**vars(cls), **deferred_fields(cls)},
            inspect.get_annotations(cls),
        )
        # Pydantic builds a model field from the added ``id`` annotation after
        # this hook.
        inject_id_when_undeclared(cls)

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
            computed,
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
        adopt_mixin_declarations(cls)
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
        beside: list[str] = []
        for name, value in list(own_annots.items()):
            if isinstance(value, ValueObject):
                refuse_field_call_on_descriptor(name, value, namespace.get(name))
                setattr(cls, name, value)
                value.__set_name__(cls, name)
                to_remove.append(name)
            elif isinstance(namespace.get(name), ValueObject):
                beside.append(name)
                to_remove.append(name)
        check_annotations_beside(cls, own_annots, beside)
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
            refuse_association_field(
                cls.__name__, DomainObjects.PROJECTION, field_name, field_obj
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
        fields_dict.update(computed_fields(cls))

        setattr(cls, _FIELDS, fields_dict)

        _refuse_projection_id_without_identifier_role(cls)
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

        if is_rebuilding():
            kwargs = without_computed(type(self), kwargs)
        else:
            refuse_init_false(type(self), kwargs)
            fill_time_roles(type(self), kwargs)

        # A flattened value object key such as ``address_street`` and the
        # ``ValueObject`` values must not reach Pydantic's ``__init__``,
        # because ``extra="forbid"`` rejects them.
        projection_cls = type(self)
        flattened = _pop_flattened_value_object_keys(projection_cls, kwargs)
        values = _split_init_values(
            kwargs,
            set(),
            lambda name: self._is_vo_descriptor(projection_cls, name),
        )

        stack: list[dict[str, Any]] = getattr(_projection_init_context, "stack", [])
        depth_before_init = len(stack)
        stack.append(
            {
                "descriptor_kwargs": values.descriptor_kwargs,
                "shadow_kwargs": values.shadow_kwargs,
                "failures": flattened,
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
            _collect_identity_overflow(
                projection_cls, values.kwargs, collected_errors, collected_codes
            )
            for name, err in flattened:
                _merge_validation_error(collected_errors, collected_codes, name, err)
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
    def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
        """Build an instance from ``data`` through the constructor.

        Every field check and default fill runs as in the constructor. Each
        dict on a value object field, or in a list, set or dict of value
        objects, becomes an object of that value object class. A ``from_dict``
        that the nested class overrides runs in create mode only. ``data`` and
        the dicts inside it stay unchanged.

        Rebuild mode also takes ``init=False`` fields. It calls no ``auto``
        generator and fills no time field, so it raises when the identifier, a
        time field or an ``auto()`` field is absent. It skips the length limit
        of a generated UUID identifier, and a required ``ValueObject`` field
        accepts ``None``. Any other absent field takes its default or the value
        of its factory, and a required field with neither raises.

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
                field. Rebuild mode refuses every underscore key
                and an absent value that it does not generate. One error
                holds the failures of the whole tree. After a refused underscore
                or ``init=False`` key, an absent value that rebuild mode does not
                generate or a failed nested build, the error also names each
                ``ValueObject`` value passed to the constructor whose check
                raises ``ValidationError``. A class with its own ``__init__``
                does not get these ``ValueObject`` errors. When the constructor
                call on the incomplete values raises an exception other than
                ``ValidationError``, such as a ``RuntimeError`` from a validator,
                the error leaves out the errors of that call and keeps the rest.
                When the check of a ``ValueObject`` value raises one, the error
                leaves out only that value.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    @override
    def model_post_init(self, context: Any, /) -> None:
        ctx = _pop_init_context(_projection_init_context)
        descriptor_kwargs: dict[str, Any] = ctx["descriptor_kwargs"]
        shadow_kwargs: dict[str, Any] = ctx["shadow_kwargs"]

        failures: list[tuple[str, ValidationError]] = list(ctx.get("failures", ()))
        overflow = generated_identity_overflow(type(self), self.__dict__)
        if overflow is not None:
            failures.append(overflow)
        _assign_descriptor_values(self, descriptor_kwargs, failures)
        _raise_descriptor_failures(self, failures, descriptor_kwargs, shadow_kwargs)

        bind_fields(self)
        self._initialized = True

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)
        if name in self.__class__.model_fields and getattr(self, "_initialized", False):
            self._set_model_field(name, value)
        elif getattr(self, "_initialized", False) and self._is_vo_descriptor(
            type(self), name
        ):
            # ``object.__setattr__`` runs the ``ValueObject`` descriptor and
            # bypasses Pydantic.
            object.__setattr__(self, name, value)
            self._state.mark_changed()
        else:
            _refuse_flattened_value_object_name(self, name)
            super().__setattr__(name, value)

    def _set_model_field(self, name: str, value: Any) -> None:
        refuse_frozen_assignment(self, name)
        if (
            is_tracked(value)
            and value._take_write_back()
            and value is self.__dict__.get(name)
        ):
            # ``tags += [...]`` ends by assigning the field its own list. The
            # ``+=`` call already checked the change.
            self._state.mark_changed()
            return
        if name == getattr(type(self), _ID_FIELD_NAME, None):
            existing = getattr(self, name, None)
            if existing is not None and value != existing:
                raise InvalidOperationError("Identifiers cannot be changed once set")

        check_status_assignment(self, name, getattr(self, name, None), value)
        try:
            with _restore_on_failure(self):
                super().__setattr__(name, value)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e
        self.__dict__[name] = bind(self.__dict__[name], self, name)

        # Mark projection as changed so repository persists updates
        self._state.mark_changed()

    @override
    def __delattr__(self, name: str) -> None:
        refuse_computed_assignment(self, name)
        if name in type(self).model_fields and getattr(self, "_initialized", False):
            refuse_frozen_assignment(self, name)
        super().__delattr__(name)

    @override
    def __copy__(self) -> Self:
        """Return a shallow copy with its own state and its own lists, dicts and sets."""
        copied = super().__copy__()
        copied._state = self._state.copy()
        # A shallow copy shares the field's lists, dicts and sets, which belong
        # to this projection, so a change through the copy would assign this one.
        bind_fields(copied)
        return copied

    @override
    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> Self:
        copied = super().__deepcopy__(memo)
        bind_fields(copied)
        return copied

    @override
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self:
        copied = super().model_copy(update=update, deep=deep)
        # Pydantic writes ``update`` into the copy's ``__dict__``, past
        # ``__setattr__``.
        bind_fields(copied)
        return copied

    @override
    def __setstate__(self, state: dict[Any, Any]) -> None:
        super().__setstate__(state)
        # Unpickling skips ``model_post_init``.
        bind_fields(self)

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
            value = _field_value(self, fname)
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


@contextmanager
def _restore_on_failure(projection: BaseProjection) -> Iterator[None]:
    """Put back the field values and the changed mark when the block raises, then re-raise.

    A Pydantic validator can change another field before it refuses the value. An
    in-place change it made to that field's list, dict or set stays, because the
    values are not copied.
    """
    values = dict(projection.__dict__)
    fields_set = set(projection.__pydantic_fields_set__)
    changed = projection._state._changed
    try:
        yield
    except BaseException:
        projection.__dict__.clear()
        projection.__dict__.update(values)
        object.__setattr__(projection, "__pydantic_fields_set__", fields_set)
        projection._state._changed = changed
        raise


def _refuse_projection_id_without_identifier_role(cls: type) -> None:
    """Raise ``IncorrectUsageError`` when projection *cls* has a field named ``id`` that is not its identifier.

    The check covers an abstract projection too.
    """
    id_named = getattr(cls, _FIELDS, {}).get("id")
    if id_named is None or getattr(id_named, "identifier", False):
        return
    # ``Domain.init()`` builds a deferred ``field()`` once its annotation
    # resolves, so its ``identifier`` option is not on the model field yet.
    if not any(
        deferred_fields(klass)["id"].options.get("identifier")
        for klass in cls.__mro__
        if "id" in deferred_fields(klass)
    ):
        raise IncorrectUsageError(id_without_identifier_role_message(cls.__name__))


def _refuse_identifier_on_plain_base(cls: type) -> None:
    """Raise when a plain base class of projection *cls* declares an identifier that *cls* does not take.

    A plain base class is one that is not a Pydantic model. The function does
    not check a name that *cls* or an earlier base declares. A mixin field that
    *cls* took as its own counts as declared by *cls*.

    Raises:
        IncorrectUsageError: A plain base class of *cls* marks a name
            ``identifier=True``, and neither *cls* nor an earlier base declares
            that name.
    """
    # A name that the class or an earlier base declares shadows the base's.
    shadowed = {*vars(cls), *inspect.get_annotations(cls)}
    for base in cls.__mro__[1:]:
        if base is object:
            continue
        namespace = vars(base)
        annotations = inspect.get_annotations(base)
        names = {**namespace, **annotations}.keys() - shadowed
        shadowed |= names
        if issubclass(base, BaseModel):
            continue
        for name in names:
            if not name.startswith("_") and _declares_identifier(
                namespace.get(name), annotations.get(name)
            ):
                raise IncorrectUsageError(
                    f"Projection `{cls.__name__}` inherits the identifier "
                    f"`{name}` from `{base.__name__}`, which is not a "
                    f"projection. `{cls.__name__}` does not take that "
                    f"identifier. Declare `{name}` on `{cls.__name__}` or on an "
                    f"abstract projection base."
                )


def _track_projection_id_field(cls: type) -> None:
    """Record the name of the field marked ``identifier=True`` on projection *cls*.

    Raises:
        IncorrectUsageError: *cls* has a field named ``id`` that is not its
            identifier.
        NotSupportedError: More than one field is marked, such as the ``id``
            a base adds and an identifier the subclass declares.
    """
    _refuse_projection_id_without_identifier_role(cls)
    fields = getattr(cls, _FIELDS, {})
    id_fields = [
        field for field in fields.values() if getattr(field, "identifier", False)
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
        IncorrectUsageError: The projection has a field named ``id`` that is
            not its identifier, or does not declare the identifier that a
            plain base class marks.
            A concrete projection also raises it for a unique ``str`` field
            with no ``max_length``, and for such an identifier when a database
            stores the projection. An ``auto()`` identifier on the ``uuid``
            identity strategy needs none.
        NotSupportedError: The projection marks more than one identifier
            field, or names neither a database nor a cache.
    """
    if "limit" in opts and opts["limit"] is not None and opts["limit"] < 0:
        opts["limit"] = None

    base_cls = BaseProjection

    _refuse_identifier_on_plain_base(element_cls)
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

    if not (projection_cls.meta_.database or projection_cls.meta_.cache):
        raise NotSupportedError(
            f"{projection_cls.__name__} projection needs to have either a database or a cache provider"
        )

    if projection_cls.meta_.cache:
        projection_cls.meta_.database = None

    if not projection_cls.meta_.abstract:
        # A cache has no column, so its identifier needs no length unless it
        # sets `unique=True` or an `Index` names it. `validate_indexes` checks
        # the `Index` at `Domain.init()`.
        refuse_unbounded_key_strings(
            projection_cls, domain, check_identifier=not projection_cls.meta_.cache
        )

    return element_cls


def validate_order_by(projection_cls: type[BaseProjection]) -> None:
    """Validate the ``order_by`` option of a projection.

    Call it after the projection's string references are resolved, as
    ``Domain.init()`` does. Before then, the attributes of a value object field
    are unknown.

    Raises:
        IncorrectUsageError: ``order_by`` is not a tuple or list, or an entry is
            not a field name or a value object attribute's path, such as
            ``ship__city``, with an optional leading ``-``,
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
    # ``name_translation`` imports modules that import this one.
    from protean.infra.name_translation import QueryNames  # noqa: PLC0415

    name = projection_cls.__name__
    try:
        target = QueryNames(projection_cls).parse_sort_key(entry)[0].field
    except KeyError as exc:
        raise IncorrectUsageError(
            f"`order_by` on projection '{name}' names '{entry}': {exc.args[0]}."
        ) from None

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
    python_type: Any = field_obj._stored_type
    members = (
        typing.get_args(python_type)
        if typing.get_origin(python_type) in (types.UnionType, typing.Union)
        else (python_type,)
    )
    return any(
        (typing.get_origin(member) or member) in (list, dict) for member in members
    )
