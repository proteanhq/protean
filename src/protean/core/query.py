"""The query base class and the factory that registers a query."""

import contextlib
import inspect
import json
from typing import TYPE_CHECKING, Any, ClassVar, Generic, Self, cast, override

from pydantic import ConfigDict
from pydantic import ValidationError as PydanticValidationError
from typing_extensions import TypeVar

from protean.core.value_object import ReadOnlyFields
from protean.exceptions import (
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields.base import FieldBase
from protean.fields.computed import computed
from protean.fields.computed_fields import (
    check_computed_methods,
    computed_fields,
    refuse_computed_assignment,
)
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.legal_types import refuse_association_field
from protean.fields.resolved import ResolvedField, validation_error_from_pydantic
from protean.fields.spec import (
    FieldSpec,
    _FieldDeclaration,
    adopt_mixin_declarations,
    check_annotations_beside,
    fill_time_roles,
    is_rebuilding,
    refuse_frozen,
    refuse_init_false,
    refuse_reserved_field_name,
    refuse_save_time_role,
    refuse_transitions,
    resolve_fieldspecs,
)
from protean.utils import (
    DomainObjects,
    _check_part_of_kind,
    _derive_element_class,
    _refuse_positional,
    _reject_invariants,
)
from protean.utils.class_form import check_held
from protean.utils.container import Element, OptionsMixin
from protean.utils.element_metaclass import ElementModelMetaclass
from protean.utils.eventing import _annotate_value_object_fields
from protean.utils.from_dict import build_from_dict
from protean.utils.reflection import (
    _FIELDS,
    _field_value,
)

if TYPE_CHECKING:
    from protean.domain import Domain

# A phantom type parameter for the type a query's handler returns. It appears
# in no field and has no runtime effect. ``BaseQuery[OrderSummary]`` lets
# ``domain.dispatch`` resolve the result type statically. The ``Any`` default
# (PEP 696) makes a bare ``BaseQuery`` subclass ``BaseQuery[Any]``, so a checker
# running ``disallow_any_generics`` does not ask users to spell the parameter.
# ``typing.TypeVar`` takes a default only from Python 3.13.
TResult = TypeVar("TResult", default=Any)


_QUERY_IMMUTABLE = "Query objects are immutable and cannot be modified once created"


class BaseQuery(
    Element,
    ReadOnlyFields,
    OptionsMixin,
    Generic[TResult],
    metaclass=ElementModelMetaclass,
):
    """Base class for queries, immutable objects that carry a request to read a projection.

    Name a query with a descriptive verb, such as ``GetOrdersByCustomer``. A
    query handler processes it. Setting a field after construction raises
    ``IncorrectUsageError``. A query accepts only basic field types and
    ``ValueObject`` fields. A ``Reference`` or association field raises
    ``IncorrectUsageError`` when the class is defined.

    A query may declare the type its handler returns by subscripting the base:
    ``class GetOrderSummary(BaseQuery[OrderSummary])``. ``domain.dispatch`` then
    returns ``OrderSummary`` to a type checker. A bare ``BaseQuery`` subclass
    dispatches to ``Any``.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``part_of`` | ``type`` or ``str`` | ``None`` | The projection this query reads, as the class or its name. Required unless ``abstract`` is ``True``. |
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other queries and needs no ``part_of``. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this query. |

    Args:
        *args: Not accepted. A positional argument raises ``TypeError``.
        **kwargs: Field values for the query.

    Raises:
        TypeError: A positional argument is passed.
        ValidationError: When a field value fails validation.

    Example::

        GetOrdersByCustomer(customer_id="abc", status="pending")
        GetOrdersByCustomer(**(template | {"page": 2}))
    """

    element_type: ClassVar[str] = DomainObjects.QUERY
    _immutable_message: ClassVar[str] = _QUERY_IMMUTABLE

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
            cls._init_query_subclass()

    @classmethod
    def _init_query_subclass(cls) -> None:
        refuse_reserved_field_name(cls)
        _reject_invariants(cls, DomainObjects.QUERY)
        # ``__pydantic_init_subclass__`` fills this in once Pydantic has built
        # ``model_fields``.
        setattr(cls, _FIELDS, {})

        adopt_mixin_declarations(cls)
        check_computed_methods(cls)
        cls._convert_vo_descriptors()

        # Pydantic reads the annotations after this hook returns. The
        # ``FieldSpec`` declarations must resolve before that.
        cls._resolve_fieldspecs()

        cls.__validate_for_basic_field_types()

    if TYPE_CHECKING:
        # Declared for static checkers only. ``set_query_type`` in
        # ``protean.domain`` assigns the type string at registration.
        __type__: ClassVar[str]

    model_config = ConfigDict(
        extra="forbid",
        validate_default=True,
        ignored_types=(
            FieldSpec,
            _FieldDeclaration,
            FieldBase,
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

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> "BaseQuery[Any]":
        # ``BaseQuery[Result]`` is a distinct class that pydantic builds for the
        # parametrized base, so ``cls is BaseQuery`` alone would let it through.
        # Its generic metadata still points back at ``BaseQuery`` as the origin,
        # which a real subclass never does.
        if cls is BaseQuery or cls.__pydantic_generic_metadata__["origin"] is BaseQuery:
            raise NotSupportedError("BaseQuery cannot be instantiated")
        if not cls.meta_.abstract:
            check_held(cls)
        return super().__new__(cls)

    @classmethod
    def _convert_vo_descriptors(cls) -> None:
        """Replace ``ValueObject`` field descriptors with plain type annotations.

        Both ``email = ValueObject(Email)`` and ``email: ValueObject(Email)``
        become the equivalent of ``email: Email | None = None``. A query needs
        no shadow fields, because a value object serializes as a nested dict.
        """
        own_annots = inspect.get_annotations(cls)

        assigned = {
            name: value
            for name, value in vars(cls).items()
            if isinstance(value, ValueObjectField)
        }
        check_annotations_beside(cls, own_annots, assigned)
        defaults_to_set = _annotate_value_object_fields(own_annots, assigned, vars(cls))

        defaults_to_set.update(
            _annotate_value_object_fields(own_annots, dict(own_annots), vars(cls))
        )

        for name in assigned:
            # A parent class's ``__init_subclass__`` may have removed it already.
            with contextlib.suppress(AttributeError):
                delattr(cls, name)

        for name, default in defaults_to_set.items():
            setattr(cls, name, default)

        cls.__annotations__ = own_annots

    @classmethod
    def _resolve_fieldspecs(cls) -> None:
        resolve_fieldspecs(cls)
        refuse_transitions(cls, "A query")
        refuse_frozen(cls, "A query")
        refuse_save_time_role(cls, "A query")

    @classmethod
    def __validate_for_basic_field_types(cls) -> None:
        for field_name, field_obj in vars(cls).items():
            refuse_association_field(
                cls.__name__, DomainObjects.QUERY, field_name, field_obj
            )

    @classmethod
    @override
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)

        # ``model_fields`` is complete only from this hook on.
        fields_dict: dict[str, ResolvedField] = {}
        for fname, finfo in cls.model_fields.items():
            fields_dict[fname] = ResolvedField(fname, finfo, finfo.annotation)
        fields_dict.update(computed_fields(cls))
        setattr(cls, _FIELDS, fields_dict)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if args:
            _refuse_positional(type(self))
        if not is_rebuilding():
            refuse_init_false(type(self), kwargs)
            fill_time_roles(type(self), kwargs)

        try:
            super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

        self._freeze_fields()
        object.__setattr__(self, "_initialized", True)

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
        time field or an ``auto()`` field is absent. Any other absent field takes
        its default or the value of its factory, and a required field with
        neither raises.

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
                or ``@computed`` field. Rebuild mode refuses every underscore key
                and an absent value that it does not generate. One error
                holds the failures of the whole tree. It leaves out the field
                checks of the outer class when code of that class, such as a
                validator, raises anything other than ``ValidationError`` on the
                incomplete values.
        """
        return build_from_dict(cls, data, rebuild=rebuild)

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        refuse_computed_assignment(self, name)
        if not getattr(self, "_initialized", False):
            super().__setattr__(name, value)
        else:
            raise IncorrectUsageError(_QUERY_IMMUTABLE)

    @property
    def payload(self) -> dict[str, Any]:
        """Field values of the query in serialized form, keyed by field name."""
        return {
            fname: shim.as_dict(_field_value(self, fname))
            for fname, shim in getattr(self, _FIELDS, {}).items()
        }

    @override
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BaseQuery) or type(other) is not type(self):
            return False
        return self.payload == other.payload

    @override
    def __hash__(self) -> int:
        return hash(json.dumps(self.payload, sort_keys=True))

    def to_dict(self) -> dict[str, Any]:
        """Return a copy of ``payload``."""
        return self.payload.copy()


def query_factory[T](element_cls: type[T], domain: Any, **opts: Any) -> type[T]:
    """Build a query class from ``element_cls`` and the decorator options."""
    base_cls = BaseQuery

    element_cls = _derive_element_class(element_cls, base_cls, **opts)

    # The cast exposes ``meta_`` to type checkers. The function returns
    # ``element_cls`` to keep the unbounded ``T`` return type.
    query_cls = cast("type[BaseQuery[Any]]", element_cls)

    if not query_cls.meta_.part_of and not query_cls.meta_.abstract:
        raise IncorrectUsageError(
            f"Query `{query_cls.__name__}` needs to be associated with a projection"
        )

    _check_part_of_kind(query_cls)

    return element_cls
